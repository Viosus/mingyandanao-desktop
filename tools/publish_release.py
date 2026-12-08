# -*- coding: utf-8 -*-
"""把刚出炉的安装包发布出去：云服务器网页下载（没配就如实跳过）。

v0.4.1 收尾（2026-08-30）补的本地目录发布；2026-08-31 用户拍板「和明言大脑
一样开放网页下载」，加了云端一路——同一台阿里云 ECS，照明言大脑的路子：
**免登录下载页 + 恒定下载链接**（明言大脑是 FastAPI 动态页 + APK 原地覆盖；
ERPF 没有服务端进程，用 nginx 静态目录 + 发布时现生成的 index.html，效果一样）。

用法：手动跑，`--help` 看参数，先 `--dry-run` 看一遍再真发。
（2026-10-04 起 `build_installer.bat` 只构建、不再自动调本脚本：发版机上 web_release 是配好的，
原先「试打一个包」就等于「发到下载页」，于是发版的人都绕开那个脚本手工打。）

配置都在 `config/paths.yaml`（模板见 paths.example.yaml）：
- `web_release:` —— ssh_target / remote_dir / public_url 三项全填才上传，
  任一留空**如实说并跳过**——不猜地址、不往任何没被指定的地方传文件。
- （原 `release_dir` 本地 / 共享盘取包目录 2026-09-15 删：用户「指向本地目录的配置全不留」。
  实施人员从下载页取包。）

云端发布动作：
1. 生成静态下载页 index.html（版本号/大小/SHA-256/发布时间都烤在页里，
   2026-11-17 起与官网同一套 VI 三蓝深底、顶栏链官网 / 使用手册 / 手机版下载页）；
2. 把安装包装一份 zip（2026-09-06 加，理由见 build_zip：http 站点上浏览器会拦 exe）；
3. scp 传 带版本号的安装包 + zip + ERPF-最新版本.txt + index.html 到 remote_dir
   （两个恒定名 ERPF-Setup-latest.exe / .zip 由服务器端 cp 复制出来）；
4. 服务器上 chmod 保证 nginx（www-data）读得到；
5. **最后**传一份签过名的更新清单 `ERPF-latest{后缀}.json`（2026-10-11 加，应用内自动更新读它）。

【2026-10-11 应用内自动更新：签名 JSON 清单】
客户端（`bll/update/`）定期取下载目录里的 `ERPF-latest.json` / `ERPF-latest-win7.json`，用**编译进
程序的 Ed25519 公钥**（`bll/update/manifest.PUBLIC_KEYS`）验签，验过了才按里面的 `file` / `sha256` /
`size` 去下载安装包。本脚本是发布那一侧：
- 私钥只在发版机 `<data_root>/config/erpf_release_key.pem`（`tools/make_release_key.py` 生成一次；
  `paths.yaml` 的 `web_release.signing_key` 可改位置），不进 git、不进安装包；
- **没有私钥、读不出、签出来的清单用程序里的公钥验不过——真发时一律在上传任何文件之前停下**
  （与 `check_build_is_publishable` 同一个 fail-closed 口径）：传上去一份验不过的清单，每台机器
  的自动更新都会对着它说「签名不对」，比没有清单糟；
- 清单**排在最后一步传**：先传包、服务器上 cp 出恒定名，再传 JSON。反过来的话客户端会读到一份
  指着还不存在的文件的清单；
- `--dry-run` 把 JSON 写到安装包旁边（`dist_installer/`）并说签没签上，没有私钥就说真发会在哪里停。
下载页、文本清单、恒定名那几份文件名与顺序一个字没动（Win10 名字不变那条照旧）。

nginx 侧的 location /erpf/ 是一次性配好的（见 docs/发版与运维.md，内部文档，不随安装包发布）。
"""

from __future__ import annotations

import hashlib
import json
import re
import shlex
import subprocess
import sys
import zipfile
from collections.abc import Iterable
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

#: 清单结构版本（`payload.schema`）。客户端只认它认识的号，改了形状就加一。
UPDATE_SCHEMA = 1
#: 签名私钥在数据盘上的缺省文件名（`<data_root>/config/` 下；`paths.yaml` 的 `web_release.signing_key` 可改）。
SIGNING_KEY_NAME = "erpf_release_key.pem"
#: `bll/update/manifest.py` 没写 `CURRENT_KEY_ID` / `KEY_ID` 时用的 key_id（第一把钥匙是 2026-10 生成的）。
DEFAULT_KEY_ID = "2026-10"

#: 下载目录里每个变体最多留几版（2026-09-16 用户：「留0.6.12，以后最多只留两版，其他删除」）。
#: 当天实查：`/opt/erpf/dist` 从 0.4.1 一路堆到 0.6.12 共 5.8 GiB，发版脚本、cron、
#: 运维文档三处都没有任何清理动作，而下载页只链**恒定名**与**当前这一版**的带版本号文件
#: （实查 href 共 10 条），更早的带版本号包从页面上根本够不着；nginx 近两周日志里
#: `latest.*` 一族 89 次下载，旧版每个 1～3 次（就是我们自己发版后核验的那几次）。
#: 照 09-16 那天一天四版、每版两变体约 380 MB 的节奏，40G 的盘两周就满。
#: **按变体各留两版，不是整个目录留两版**——Win7 有时落后 Win10 好几版（0.5.9 之后直接
#: 跳到 0.6.2），按目录统一算会把 Win7 现役那份删掉；这也正是 `_publish_web`
#: 「只碰这个变体自己的文件名」的既有口径（2026-09-09「win10 版本不变」）。
KEEP_VERSIONS = 2


class Variant:
    """一个可发布的版本变体（2026-09-09 用户：「做一个 win7 能用的版本发布网上，win10 版本不变」）。

    **Win10 那份的文件名一个字都不变**（suffix 为空串）——已经发出去的下载链接
    `ERPF-Setup-latest.exe` 必须照旧有效，这是「win10 版本不变」的字面要求。
    Win7 那份一律加 `-win7` 后缀，两份在同一个目录里并排放，互不覆盖。
    """

    def __init__(self, key: str, suffix: str, title: str, note: str, dist_name: str):
        self.key = key
        self.suffix = suffix
        self.title = title            # 下载页上的小标题
        self.note = note              # 一句话说明该谁下
        self.dist_name = dist_name    # dist/ 下的产物目录名，闸门读它的 build_info.json

    def setup_name(self, version: str) -> str:
        return f"ERPF-Setup-{version}{self.suffix}.exe"

    @property
    def latest(self) -> str:
        return f"ERPF-Setup-latest{self.suffix}.exe"

    @property
    def latest_zip(self) -> str:
        return f"ERPF-Setup-latest{self.suffix}.zip"

    @property
    def latest_raw(self) -> str:
        """同一个安装包、换个浏览器不认识的扩展名（2026-09-06 加，理由见下载页「下载被拦住了」段）。
        SmartScreen 盯的是 exe/msi/zip 这些眼熟的容器；.dat 不在名单里，下下来改回 .exe 就能装。"""
        return f"ERPF-Setup-latest{self.suffix}.dat"

    @property
    def manifest(self) -> str:
        return f"ERPF-最新版本{self.suffix}.txt"

    @property
    def manifest_json(self) -> str:
        """应用内自动更新读的签名清单（2026-10-11）：`ERPF-latest.json` / `ERPF-latest-win7.json`。"""
        return f"ERPF-latest{self.suffix}.json"


VARIANTS = {
    "win10": Variant(
        "win10", "", "Windows 10 / 11",
        "绝大多数机器下这个。界面与性能都更好（Qt6）。",
        "ERPF"),
    "win7": Variant(
        "win7", "-win7", "Windows 7 SP1 / 8",
        "只有老机器才需要。打开提示缺 api-ms-win-core-path-l1-1-0.dll 的，就是它。",
        "ERPF-win7"),
}


def build_zip(setup: Path, manifest: str, variant: "Variant | None" = None) -> Path:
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
        z.writestr((variant or VARIANTS["win10"]).manifest, manifest)
    return out


def build_manifest(version: str, setup_name: str, sha: str, now: datetime,
                   variant: "Variant | None" = None) -> str:
    """版本清单正文（本地目录与云端放的是同一份）。"""
    v = variant or VARIANTS["win10"]
    return (
        f"版本：{version}\n"
        f"适用系统：{v.title}\n"
        f"发布时间：{now:%Y-%m-%d %H:%M:%S}\n"
        f"文件：{setup_name}（{v.latest} 是同一份）\n"
        f"SHA-256：{sha}\n"
        f"浏览器拦下 exe 时：改下 {v.latest_zip}（解压即是同一个安装包），\n"
        f"或下 {v.latest_raw} 后把扩展名改回 .exe。\n"
    )


# ---------------------------------------------------------------- 签名的更新清单（2026-10-11）

def _update_module():
    """`bll.update.manifest`（客户端验签那一侧写的，签名 / 验签 / 公钥表都以它为准）。

    按名字现导、不在模块顶上导：发版脚本在它还没进仓库的那段时间也要能 `--help` / 跑别的闸门，
    真要签名时才说「程序里还没有 bll/update/manifest.py」。"""
    from bll.update import manifest  # noqa: PLC0415

    return manifest


def current_key_id() -> str:
    """这把钥匙的编号（写进清单的 `key_id`，客户端按它在 `PUBLIC_KEYS` 里挑公钥）。

    以 `bll/update/manifest.py` 为准：先 `CURRENT_KEY_ID`，再 `KEY_ID`，都没有退回 `DEFAULT_KEY_ID`。
    两边各写一份编号的下场就是「签的是 A、客户端找的是 B」。"""
    try:
        mod = _update_module()
    except ImportError:
        return DEFAULT_KEY_ID
    for name in ("CURRENT_KEY_ID", "KEY_ID"):
        value = str(getattr(mod, name, "") or "").strip()
        if value:
            return value
    return DEFAULT_KEY_ID


def signing_key_path(cfg: dict) -> Path:
    """签名私钥在哪：`web_release.signing_key` 填了就是它，留空 = `<data_root>/config/erpf_release_key.pem`。

    走 `bll.config.data_path`（「data_root 只认一处」，2026-10-04）——隔离时跟着数据盘一起换，
    测试与 `--dry-run` 永远够不着发版机真正那把钥匙之外的位置。"""
    from bll.config import data_path  # noqa: PLC0415

    custom = str((cfg or {}).get("signing_key") or "").strip()
    if custom:
        return Path(custom).expanduser()
    return data_path("config", SIGNING_KEY_NAME)


def load_signing_key(cfg: dict) -> tuple:
    """读签名私钥。返回 (PEM 字节, "") 或 (None, 中文原因)。**查不到就是不能发**（fail-closed）。"""
    path = signing_key_path(cfg)
    if not path.is_file():
        return None, (f"没有签名私钥 {path}——先跑一次 tools/make_release_key.py 生成"
                      f"（或在 paths.yaml 的 web_release.signing_key 指到它）。")
    try:
        pem = path.read_bytes()
    except OSError as exc:
        return None, f"签名私钥 {path} 读不出来（{exc.__class__.__name__}）。"
    if b"ENCRYPTED" in pem:
        return None, f"签名私钥 {path} 是带口令的 PEM，发版脚本不认口令；要一把不加密的 PKCS8 私钥。"
    if b"PRIVATE KEY" not in pem:
        return None, f"{path} 不是 PEM 私钥（里面没有 PRIVATE KEY 那一段）。"
    return pem, ""


def build_update_manifest(version: str, variant: Variant, setup_name: str, size: int,
                          sha: str, now: datetime, notes: str = "") -> dict:
    """更新清单的 payload（还没签名的那一份）。

    `variant` 写的是 `Variant.key`（win10 / win7），客户端按自己那份的 key 认；`sha256` 与文本清单上
    印的是同一个十六进制；`published_at` 与下载页、文本清单用同一个 `now`。`notes` 现在留空，
    `--notes` 可以填一句给客户端显示的话。"""
    return {
        "schema": UPDATE_SCHEMA,
        "variant": variant.key,
        "version": str(version),
        "file": str(setup_name),
        "size": int(size),
        "sha256": str(sha),
        "published_at": f"{now:%Y-%m-%d %H:%M:%S}",
        "notes": str(notes or ""),
    }


def signed_update_doc(payload: dict, key_pem) -> tuple:
    """签名 + 用**程序里编译进去的公钥**反验一遍。返回 (清单, "") 或 (None, 中文原因)。

    为什么签完还要验：私钥与 `PUBLIC_KEYS` 里那把公钥对不上（换过钥匙没改代码、key_id 写错）时，
    发出去的清单每台机器都验不过——在发版机上就能查出来的事，不该等客户机器报。"""
    try:
        mod = _update_module()
    except ImportError:
        return None, "程序里还没有 bll/update/manifest.py（签名与验签都在它里面），签不了更新清单。"
    try:
        doc = mod.sign(payload, key_pem, current_key_id())
    except Exception as exc:  # noqa: BLE001 - 私钥格式不对、不是 Ed25519 …… 一律说人话
        return None, f"更新清单没签成（{exc.__class__.__name__}：{exc}）。"
    got, why = mod.verify(doc)
    if got is None:
        return None, (f"签出来的更新清单用程序里的公钥验不过（{why}）——私钥与 bll/update/manifest.py 里"
                      f" key_id「{doc.get('key_id')}」那把公钥对不上。")
    return doc, ""


def update_manifest_text(doc: dict) -> str:
    """落盘 / 上传用的 JSON 文本（缩进只为人读；签名算的是 `canonical_bytes`，与缩进无关）。"""
    return json.dumps(doc, ensure_ascii=False, indent=2) + "\n"


#: 顶栏四项（2026-11-17 用户「把电脑版和手机版的下载页和公司介绍页做链接，美术风格要统一」）。
#: 顺序与字跟官网那边（明之言官网 / 使用手册）对过：官网首页、使用手册、本页、手机版下载页四处同一套。
#: 都是同一台机上的站内路径；域名备案下来、官网换了地址时改这里（手机版下载页那份在销售仓 config `app_dist.site_nav`）。
#: 手机版指明之言自己那台（/sales-mzy/dist）：电脑版安装包两家公司共用，手机版下载页上写着那一台的服务器地址。
SITE_NAV = (
    ("首页", "/mzy/"),
    ("使用手册", "/mzy/manual.html"),
    ("电脑版下载", "/erpf/"),
    ("手机版下载", "/sales-mzy/dist"),
)

#: 明之言标志（VI 矢量源取出的纯图形，与官网 `assets/mark.svg`、App 主页那枚同一组多边形）。
#: 放进页内 defs，顶栏与页脚各 `<use>` 一次；读屏不念（旁边有「明之言」三个字）。
_MARK_DEFS = """<svg class="defs" width="0" height="0" aria-hidden="true" focusable="false"><defs><g id="mark">
  <polygon fill="#48C0F0" points="0,116.67 56.42,116.67 135.09,0 78.67,0"/>
  <polygon fill="#0E8AC0" points="214.67,37.33 271.09,37.33 326.10,116.57 269.68,116.57"/>
  <polygon fill="#48C0F0" points="212.99,196.22 269.41,196.22 382.49,37.33 326.07,37.33"/>
  <polygon fill="#0E4F92" points="326.10,116.57 269.68,116.57 298.24,76.44"/>
  <polygon fill="#48C0F0" points="159.59,116.57 216.01,116.57 271.02,37.33 214.60,37.33"/>
  <polygon fill="#0E8AC0" points="78.67,0 135.09,0 216.01,116.57 159.59,116.57"/>
  <polygon fill="#0E4F92" points="135.09,0 78.67,0 107.29,41.23"/>
  <polygon fill="#0E4F92" points="214.67,37.33 242.88,77.97 271.09,37.33"/>
</g></defs></svg>"""

#: 页面样式：色值与字体栈照抄官网 `css/site.css` 顶上那组令牌（VI 三蓝 + 深底 #0C1220），
#: 手机版下载页（销售仓 `server/templates/download.html`）用的是同一份，改一处记得两处一起改。
_PAGE_CSS = """
  :root {
    --sky: #48C0F0; --mid: #0E8AC0; --deep: #0E4F92; --sky-2: #7FD3F6;
    --bg: #0C1220; --bg-alt: #0F1828; --card: #131F33;
    --line: rgba(72, 192, 240, .14); --line-strong: rgba(72, 192, 240, .32);
    --text: #E6EEF7; --text-2: #A3B3C8; --text-3: #7C8DA4;
    --warn: #B48CF0; --on-sky: #071423;
    --radius-sm: 10px; --radius: 16px;
    --font: Arial, "Source Han Sans SC", "Noto Sans SC", "Noto Sans CJK SC", "PingFang SC", "Microsoft YaHei", sans-serif;
    --mono: Consolas, Menlo, monospace;
  }
  *, *::before, *::after { box-sizing: border-box; }
  html { -webkit-text-size-adjust: 100%; }
  body { margin: 0; background: var(--bg); color: var(--text); font-family: var(--font);
         font-size: 15px; line-height: 1.75; -webkit-font-smoothing: antialiased; }
  a { color: var(--sky); }
  :focus-visible { outline: 2px solid var(--sky); outline-offset: 3px; border-radius: 6px; }
  .defs { position: absolute; width: 0; height: 0; overflow: hidden; }
  .wrap { max-width: 980px; margin: 0 auto; padding: 0 16px; }
  @media (min-width: 720px) { .wrap { padding: 0 32px; } }

  .nav { position: sticky; top: 0; z-index: 10; background: rgba(12, 18, 32, .94); border-bottom: 1px solid var(--line); }
  .nav::after { content: ""; position: absolute; left: 0; right: 0; bottom: -1px; height: 2px;
                background: linear-gradient(90deg, var(--deep), var(--mid) 45%, var(--sky)); opacity: .8; }
  @media (max-width: 719px) { .nav { position: relative; } }
  .nav-inner { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between;
               gap: 4px 24px; min-height: 64px; padding-top: 8px; padding-bottom: 8px; }
  .brand { display: inline-flex; align-items: center; gap: 12px; color: var(--text); text-decoration: none; }
  .brand-mark { display: block; width: 48px; height: auto; flex: none; }
  .brand-text { display: flex; flex-direction: column; line-height: 1.15; }
  .brand-name { font-weight: 800; font-size: 17px; letter-spacing: .08em; }
  .brand-sub { font-size: 11px; color: var(--text-3); letter-spacing: .12em; }
  .nav-links { display: flex; flex-wrap: wrap; gap: 0 22px; font-size: 14px; }
  .nav-links a { color: var(--text-2); text-decoration: none; padding: 8px 0; border-bottom: 2px solid transparent; }
  .nav-links a:hover { color: var(--text); }
  .nav-links a[aria-current="page"] { color: var(--sky); border-bottom-color: var(--sky); font-weight: 700; }

  .hero { padding: 44px 0 28px; }
  .eyebrow { display: flex; align-items: center; gap: 10px; color: var(--sky); font-size: 13px;
             font-weight: 700; letter-spacing: .14em; margin: 0 0 12px; }
  .eyebrow::before { content: ""; width: 22px; height: 2px; background: linear-gradient(90deg, var(--sky), transparent); }
  h1 { font-size: clamp(26px, 5vw, 38px); font-weight: 800; line-height: 1.25; margin: 0; letter-spacing: .01em; }
  .grad { background: linear-gradient(100deg, var(--sky), var(--sky-2) 50%, var(--sky));
          -webkit-background-clip: text; background-clip: text; color: transparent; }
  .lead { color: var(--text-2); font-size: 16px; margin: 12px 0 0; }

  .cards { display: grid; gap: 16px; margin-bottom: 16px; }
  @media (min-width: 760px) { .cards.two { grid-template-columns: 1fr 1fr; } }
  .card { background: var(--card); border: 1px solid var(--line); border-radius: var(--radius);
          padding: 22px; margin: 0 0 16px; }
  .cards .card { margin: 0; }
  .card h2 { font-size: 17px; font-weight: 700; margin: 0 0 8px; color: var(--text); }
  .card h3 { font-size: 15px; font-weight: 700; margin: 18px 0 4px; color: var(--text); }
  .card p { margin: 0 0 8px; }
  .pick { color: var(--text-3); font-size: 13px; margin: 0 0 14px; }
  .btn { display: flex; align-items: center; justify-content: center; min-height: 50px; padding: 8px 22px;
         border-radius: 999px; background: var(--sky); color: var(--on-sky); font-weight: 700; font-size: 16px;
         text-align: center; text-decoration: none; margin: 18px 0 10px; box-shadow: 0 8px 30px rgba(72, 192, 240, .22); }
  .btn:hover { box-shadow: 0 12px 36px rgba(72, 192, 240, .36); }
  table { width: 100%; border-collapse: collapse; font-size: 13px; }
  td { padding: 7px 0; vertical-align: top; border-bottom: 1px solid var(--line); }
  tr:last-child td { border-bottom: none; }
  td:first-child { color: var(--text-3); width: 92px; white-space: nowrap; padding-right: 12px; }
  td a { word-break: break-all; }
  .sha { font-family: var(--mono); font-size: 12px; color: var(--text-2); word-break: break-all; }
  .note { color: var(--text-2); font-size: 14px; }
  .note b { color: var(--text); }
  code { font-family: var(--mono); color: var(--text); background: var(--bg-alt); border: 1px solid var(--line);
         padding: 1px 6px; border-radius: 6px; }

  .footer { border-top: 1px solid var(--line); margin-top: 40px; padding: 28px 0 36px; }
  .footer-inner { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 14px; }
  .footer .brand-mark { width: 40px; }
  .muted { color: var(--text-3); font-size: 13px; }
"""


def _nav_html(current: str) -> str:
    """顶栏：标志 + 明之言，右边四项（`SITE_NAV`），本页那一项标 aria-current。"""
    links = "".join(
        f'\n      <a href="{href}"' + (' aria-current="page"' if label == current else "") + f">{label}</a>"
        for label, href in SITE_NAV)
    home = SITE_NAV[0][1]
    return f"""<header class="nav">
  <div class="wrap nav-inner">
    <a class="brand" href="{home}" aria-label="明之言 首页">
      <svg class="brand-mark" viewBox="0 0 382.489 196.218" aria-hidden="true"><use href="#mark"/></svg>
      <span class="brand-text"><span class="brand-name">明之言</span><span class="brand-sub">My DECISION</span></span>
    </a>
    <nav class="nav-links" aria-label="站点导航">{links}
    </nav>
  </div>
</header>"""


def _footer_html(year: int) -> str:
    """页脚：与官网页脚同一个样子（标志 + 公司全称）。"""
    return f"""<footer class="footer">
  <div class="wrap footer-inner">
    <div class="brand">
      <svg class="brand-mark" viewBox="0 0 382.489 196.218" aria-hidden="true"><use href="#mark"/></svg>
      <span class="brand-text"><span class="brand-name">明之言</span><span class="brand-sub">上海明之言玻璃技术有限公司</span></span>
    </div>
    <p class="muted">© {year} 上海明之言玻璃技术有限公司</p>
  </div>
</footer>"""


def _variant_card(version: str, v: Variant, info: dict, now: datetime) -> str:
    """下载页上的一张卡片（一个变体一张）。

    **每张卡说自己那一份的版本与时间**（2026-09-11 修）：两个变体不是同一次发布出来的
    ——Win7 版要在另一台装了 Python 3.8 的构建机上出，发 Win10 时它根本没重打。
    原先版本号与发布时间统统按本次发布写，于是「0.6.0·Windows 7」那颗按钮底下挂的
    其实是 0.5.9 那份包，「带版本号包 ERPF-Setup-0.6.0-win7.exe」更是 404。
    `info` 里带了版本/时间（从服务器清单读来的）就用它的，没带才退回本次发布的值。
    """
    mb = info["size"] / 1048576
    version = str(info.get("version") or version)
    published = str(info.get("published") or f"{now:%Y-%m-%d %H:%M}")
    setup_name = v.setup_name(version)
    zip_row = (
        f'        <tr><td>备选一</td><td><a href="{v.latest_zip}">{v.latest_zip}</a>'
        f"（同一个安装包，装在 zip 里）</td></tr>\n" if info.get("zip") else "")
    raw_row = (
        f'        <tr><td>备选二</td><td><a href="{v.latest_raw}">{v.latest_raw}</a>'
        f"（同一个安装包，下完把扩展名改回 .exe）</td></tr>\n")
    return f"""    <div class="card">
      <h2>{v.title}</h2>
      <p class="pick">{v.note}</p>
      <table>
        <tr><td>发布时间</td><td>{published}</td></tr>
        <tr><td>安装包大小</td><td>{mb:.1f} MB</td></tr>
        <tr><td>SHA-256</td><td class="sha">{info["sha"]}</td></tr>
      </table>
      <a class="btn" href="{v.latest}">下载安装包（{version}·{v.title}）</a>
      <table>
{zip_row}{raw_row}        <tr><td>带版本号包</td><td><a href="{quote(setup_name)}">{setup_name}</a></td></tr>
        <tr><td>版本清单</td><td><a href="{quote(v.manifest)}">{v.manifest}</a></td></tr>
      </table>
    </div>
"""


def build_download_page(version: str, now: datetime, cards: "list[tuple]") -> str:
    """静态下载页。纯文字（标志除外），禁 emoji/图形记号（产品线约定同样管网页）。

    所有事实（版本/大小/SHA-256/时间）在发布时烤进页面——没有服务端进程，
    页面永远和旁边的安装包同一次发布产出，不会互相说不上话。

    2026-09-09 起一页列**两个变体**（Win10/11 与 Win7/8）。发哪一个变体都要重新出这一页；
    另一个变体的事实**以服务器上现挂的那份为准**（见 `_page_for_all_variants`），
    连不上才退回本机现算并明说。两条都拿不到就不出那张卡，绝不写猜来的哈希。

    **2026-11-17 起又不用登录了**（用户「下载页要账号密码登录，其实完全没必要」）：11-08 安全评估加的登录框、
    下载票脚本整段拿掉，卡片直接摆出来，与手机版下载页一样谁打开都能下。包里不放密钥
    （打包剥说明文字、`verify_dist` 扫 key 形态）这一条照旧——判据一直是「拆开了也没用」，不是「拿不到」。
    页面上没有脚本、没有表单，CSP 只放内联样式。

    **同日改成官网那套样子**（用户「下载页和公司介绍页做链接，美术风格要统一」）：原先的工控绿黑换成
    官网的 VI 三蓝 + 深底，顶栏是明之言标志 + `SITE_NAV` 四项（官网首页 / 使用手册 / 本页 / 手机版下载页），
    页脚同官网。样式在 `_PAGE_CSS`，与手机版下载页是同一份。
    """
    cards_html = "".join(_variant_card(version, v, info, now) for v, info in cards)
    two = " two" if len(cards) > 1 else ""
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'self'; style-src 'unsafe-inline'; form-action 'none'; base-uri 'none'">
<meta name="referrer" content="no-referrer">
<title>电脑版下载 · 明言大脑</title>
<style>{_PAGE_CSS}</style>
</head>
<body>
{_MARK_DEFS}
{_nav_html("电脑版下载")}
<main class="wrap">
  <section class="hero">
    <p class="eyebrow">电脑版下载</p>
    <h1>明言大脑 <span class="grad">电脑版</span></h1>
    <p class="lead">钢化玻璃厂订单核对与 AI 交互桌面应用（Windows 64 位）· 当前版本 {version}</p>
  </section>
  <div class="cards{two}">
{cards_html}  </div>
  <div class="card note">
    <h2>不知道该下哪个</h2>
    <p>在键盘上按 <code>Win</code>+<code>R</code>，输入 <code>winver</code> 回车，
    弹出来的窗口第二行写着系统版本。写 Windows 10 或 11 的下第一个，
    写 Windows 7 或 8 的下第二个。下错了装不上或打不开，换另一个再装即可，不会弄坏数据。</p>
  </div>
  <div class="card note">
    <h2>下载被拦住了怎么办</h2>
    <p>这个安装包是公司自己出的，没有买对外的代码签名证书，
    Edge 与 Chrome 会把它当成「不常规的下载」挡下来（有时连提示都不给）。
    文件本身没问题，按下面的顺序试：</p>
    <h3>一、让浏览器放行（最快）</h3>
    <p>点下载后，在浏览器右上角或右下角的下载列表里找到被挡的那条，
    点它右边的「…」，选「保留」；如果又弹出一句「此文件可能有害」，
    点「显示更多」再点「仍然保留」。两步点完文件就下下来了。</p>
    <h3>二、下上面的 zip</h3>
    <p>解压出来就是同一个安装包。</p>
    <h3>三、下上面的 .dat</h3>
    <p>这个扩展名浏览器不拦。下完把文件名末尾的
    <code>.dat</code> 改成 <code>.exe</code> 再双击。看不到扩展名的话，
    在文件资源管理器的「查看」里勾上「文件扩展名」。</p>
    <p>在微信里点开本页是下不了的，请复制地址到 Edge 或 Chrome 里打开。
    装的时候 Windows 若提示「已保护你的电脑」，点「更多信息」再点「仍要运行」。</p>
  </div>
  <div class="card note">
    <h2>升级</h2>
    <p>升级说明：直接运行新安装包覆盖安装即可，不用先卸载；
    数据与本机配置全部保留。下载后可用清单里的 SHA-256 核对文件完整性。</p>
  </div>
</main>
{_footer_html(now.year)}
</body>
</html>
"""


def _ssh_base(cfg: dict) -> list[str]:
    base = ["-o", "BatchMode=yes", "-o", "ConnectTimeout=15"]
    key = str(cfg.get("ssh_key") or "").strip()
    if key:
        base += ["-i", str(Path(key).expanduser())]
    return base


def _publish_web(cfg: dict, setup: Path, manifest: str, page: str,
                 zip_path: Path | None = None, variant: Variant | None = None,
                 prune: "bool | None" = None, update_doc: "dict | None" = None) -> int:
    """把一个变体的包 + 新的下载页传上去。**只碰这个变体自己的文件名**，
    另一个变体在服务器上那几份原样不动（2026-09-09「win10 版本不变」）。

    `update_doc`（2026-10-11）：签过名的更新清单，**排在最后两步**传——先包、先恒定名，再它。
    调用方（`main`）在上传任何东西之前已经把「有没有私钥、签没签成」查过了，这里只管顺序。"""
    v = variant or VARIANTS["win10"]
    target, remote = str(cfg["ssh_target"]), str(cfg["remote_dir"]).rstrip("/")
    opts = _ssh_base(cfg)
    staging = setup.parent
    (staging / v.manifest).write_text(manifest, encoding="utf-8")
    (staging / "index.html").write_text(page, encoding="utf-8")
    if update_doc is not None:
        (staging / v.manifest_json).write_text(update_manifest_text(update_doc), encoding="utf-8")

    payload = [str(setup)]
    if zip_path is not None:
        payload.append(str(zip_path))
    payload += [str(staging / v.manifest), str(staging / "index.html")]
    rename_zip = f" && cp -f {zip_path.name} {v.latest_zip}" if zip_path is not None else ""

    # 上传那一步的时限单独给（2026-09-16 发 0.6.11 实测）：这条线路当天只有约 0.13 MB/s，
    # exe + zip 两百多 MB 在 600 秒里只传了 75 MB 就被本脚本自己掐断，服务器上留下一个
    # 半截的带版本号文件（恒定名与页面没动，因为它们排在大文件后面）；两个变体各撞一次。
    # 上传慢不是错，掐断才是——时限只该挡「连接死了」，不该挡「文件大、线路慢」。
    # ssh 那两步照旧 600 秒（它们只是 mkdir / cp / chmod）。
    steps = [
        (["ssh", *opts, target, f"mkdir -p {remote}"], "建远端目录", 600),
        (["scp", *opts, *payload, f"{target}:{remote}/"], "上传安装包与下载页", 6 * 3600),
        (["ssh", *opts, target,
          f"cd {remote} && cp -f {setup.name} {v.latest}"
          f" && cp -f {setup.name} {v.latest_raw}{rename_zip}"
          f" && chmod 644 * && chmod 755 ."], "服务器上落恒定名", 600),
    ]
    if update_doc is not None:
        # 更新清单**最后**传（2026-10-11）：恒定名已经指向新包之后，客户端读到的清单才不会指着一份
        # 还不存在 / 还是旧内容的文件。上一步的 `chmod 644 *` 跑在它落地之前，所以单独再给一次 644。
        steps += [
            (["scp", *opts, str(staging / v.manifest_json), f"{target}:{remote}/"], "上传更新清单", 600),
            (["ssh", *opts, target, f"cd {remote} && chmod 644 {v.manifest_json}"], "更新清单落权限", 600),
        ]
    for cmd, said, limit_s in steps:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=limit_s)
        if r.returncode != 0:
            err = (r.stderr or r.stdout or "").strip().splitlines()
            print(f"[发布] 云端发布在「{said}」这步失败：{err[-1] if err else '无输出'}")
            print("[发布] 网页上仍是旧版本，请排查后重跑本脚本。")
            return 1
    url = str(cfg.get("public_url") or "").strip()
    print(f"[发布] 云端已更新：{setup.name} 已上传，{v.latest} 已指向它。")
    if zip_path is not None:
        print(f"[发布] 同时放了 {v.latest_zip} 与 {v.latest_raw}（浏览器拦 exe 时的两条备选）。")
    if update_doc is not None:
        print(f"[发布] 更新清单 {v.manifest_json} 已传上去（key_id {update_doc.get('key_id')}，"
              f"应用内自动更新从这一刻起看得到 {update_doc.get('payload', {}).get('version')}）。")
    _prune_remote(cfg, v, enabled=prune)
    if url:
        print(f"[发布] 下载页：{url}")
    return 0


def _version_key(ver: str) -> tuple:
    """「0.6.10 比 0.6.9 新」——按段比数字，不按字符串（字符串比会把 0.6.9 排在最后）。"""
    out = []
    for part in ver.split("."):
        out.append((0, int(part), "") if part.isdigit() else (1, 0, part))
    return tuple(out)


def files_to_prune(names: Iterable[str], v: Variant,
                   keep: int = KEEP_VERSIONS) -> list[str]:
    """从服务器上的文件名清单里挑出这个变体该删的那几份（纯函数，零联网，测试锁定）。

    判据全在这里，远端只负责列目录和照名删——**能删的名字只可能是这个函数吐出来的**，
    不存在「通配符在服务器上多扫到一个」的余地。四条：
    - **只认自己变体的带版本号文件名**：`ERPF-Setup-<版本><后缀>.exe/.zip`，版本必须**数字开头**。
      于是 `ERPF-Setup-latest*`（下载页那几个按钮真正指向的文件）天然进不了名单；
      Win10 的后缀是空串，但版本那一段不许带连字符，所以 `-win7` 那几份也天然落选
      （「只碰这个变体自己的文件名」，2026-09-09「win10 版本不变」的同一条口径）。
    - **按版本号留最近 keep 版，不按 mtime**：mtime 说的是「哪份传得晚」，补传一份旧包
      就会把现役那版顶下去删掉。
    - **一版的 exe 与 zip 同进同出**，老版本没打过 zip（0.4.1 / 0.4.2）也不影响。
    - 认不出的文件名一律不动（index.html、两份清单、别人放的东西）。
      更新清单 `ERPF-latest*.json`（2026-10-11）也在这一类——正则要求 `ERPF-Setup-` 开头、版本数字起，
      它天然进不了名单；`tests/test_publish_manifest.py` 钉着。
    """
    if keep < 1:
        return []
    pat = re.compile(r"^ERPF-Setup-(\d[0-9A-Za-z.]*)" + re.escape(v.suffix) + r"\.(exe|zip)$")
    by_ver: dict[str, list[str]] = {}
    for name in names:
        m = pat.match(name.strip())
        if m:
            by_ver.setdefault(m.group(1), []).append(name.strip())
    doomed = sorted(by_ver, key=_version_key)[:-keep]
    return sorted((f for ver in doomed for f in by_ver[ver]), key=str.lower)


def prune_enabled(argv: "list[str] | None" = None) -> bool:
    """这一次发布要不要顺手清旧包。**默认不清，加 `--prune` 才清**（2026-09-17）。

    为什么默认关：上面那套判据（`files_to_prune`）有 5 条单测钉着，是纯函数、离线可验；
    而 `_prune_remote` 这条**真往服务器 `rm` 的路一次都没跑过**（作者那条会话已结束，
    在场的三个会话都不认领，erpf-55 明确说没验过）。发一版新包本身就是一次没验过的事，
    **别让同一次发布顺带第一次去删服务器上的文件**——删错了下载页当场断链，而
    「清不干净」只是多占些地方，两种失败的代价差着量级。

    验过一次之后想改回默认开，把这里改成 `"--no-prune" not in argv` 就行，
    别顺手把 `_prune_remote` 里那几条判据也一起动了。
    """
    return "--prune" in list(sys.argv if argv is None else argv)


def _prune_remote(cfg: dict, v: Variant, keep: int = KEEP_VERSIONS,
                  enabled: "bool | None" = None) -> None:
    """清掉这个变体在服务器上多余的历史包（2026-09-16 用户「以后最多只留两版」）。

    两步走：先 `ls -1` 把目录列回来交给 `files_to_prune` 定夺，再照着名字删。多一趟
    往返换来的是**判据在本机、可离线单测**，且删谁在日志里写得出名字。

    **失败一律不影响发布结果**：包已经传上去、恒定名也已经指过去了，清不干净只是多占地方。
    所以这里只如实说一句就返回，不回错误码——让「没清干净」看着像「没发出去」更糟。
    """
    if not (prune_enabled() if enabled is None else enabled):
        print("[发布] 旧包清理这次没开（要清加 --prune）：真往服务器删文件那条路还没验过。")
        return
    remote = str(cfg.get("remote_dir") or "").rstrip("/")
    target = str(cfg.get("ssh_target") or "")
    if not remote or not target or keep < 1:
        return

    def _ssh(script: str) -> subprocess.CompletedProcess | None:
        try:
            # 显式 utf-8：Windows 上 text=True 走 GBK，同文件的 `_remote_facts` 为此栽过一次。
            return subprocess.run(["ssh", *_ssh_base(cfg), target, script],
                                  capture_output=True, text=True, encoding="utf-8",
                                  errors="replace", timeout=600)
        except Exception:  # noqa: BLE001 - 连不上就当没清成，下面如实说
            return None

    def _failed(why: str) -> None:
        print(f"[发布] 旧包没清成（{why}）；包已经发出去了，只是服务器上多占些地方。")

    listed = _ssh(f"cd {remote} && ls -1")
    if listed is None or listed.returncode != 0:
        err = ((listed.stderr or listed.stdout) if listed else "").strip().splitlines()
        _failed(err[-1] if err else "连不上服务器")
        return
    doomed = files_to_prune(listed.stdout.splitlines(), v, keep)
    if not doomed:
        return
    quoted = " ".join(shlex.quote(name) for name in doomed)
    r = _ssh(f"cd {remote} && rm -f -- {quoted}")
    if r is None or r.returncode != 0:
        err = ((r.stderr or r.stdout) if r else "").strip().splitlines()
        _failed(err[-1] if err else "连不上服务器")
        return
    print(f"[发布] 清掉 {len(doomed)} 份旧包（每个变体只留最近 {keep} 版）：{'、'.join(doomed)}")


def _git(*args: str) -> str:
    # core.quotepath=false + utf-8：仓库里全是中文文件名，不指定的话拒发理由里列出来的是
    # \350\243... 八进制转义，看不出是哪个文件挡的路（铁律 6）
    # --no-optional-locks：几个会话共用这棵树，别人正提交时 `git status` 不去抢 index.lock（2026-10-04）
    out = subprocess.run(["git", "--no-optional-locks", "-c", "core.quotepath=false", *args], cwd=str(ROOT),
                         capture_output=True, text=True, encoding="utf-8",
                         timeout=30, check=True)
    return out.stdout.strip()


def _verify_dist():
    """tools/verify_dist.py（同目录）。按包名或按文件名都 import 得到：
    测试里是 `tools.publish_release`，命令行与 publish_resume 里是顶层的 `publish_release`。"""
    try:
        from tools import verify_dist
    except ImportError:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import verify_dist  # type: ignore[no-redef]
    return verify_dist


def stamp_reasons(variant: "Variant | None" = None) -> list:
    """第四条单拿出来：这个包过没过 tools/verify_dist.py（返回中文理由，空 = 过了）。

    `--allow-dirty` 只放得过「树脏 / HEAD 动过 / 构建信息不 clean」那三条；这一条它放不过
    ——没过检查的包可能缺模板、夹带真配置与 key、根本起不来（2026-10-04 复核）。"""
    v = variant or VARIANTS["win10"]
    return _verify_dist().stamp_problems(ROOT / "dist" / v.dist_name)


def check_build_is_publishable(variant: "Variant | None" = None) -> tuple[bool, list[str]]:
    """能不能把这个包发给客户。返回 (放行, 中文理由清单)。

    2026-09-08 加。起因：**打包读的是工作树，不是 commit**——PyInstaller 收磁盘上当前的
    bll/ activity/，erpf.iss 的 [Files] 直接从 ..\\docs、..\\config、..\\tools 取。任何一条会话
    没提交的改动，只要构建那一刻躺在树里就进了安装包，事后 git 历史里一点痕迹都没有。

    查三条，缺一不可（少一条就有窗口能钻，三条是 erpf-32 2026-09-08 补齐的）：
      1. `build_info.json` 里 clean 为真 —— PyInstaller 阶段那一刻树是干净的；
      2. 当前 HEAD 与 build_info 记的一致 —— 构建之后有人提交过就拦；
      3. 此刻 `git status --porcelain` 仍为空 —— **PyInstaller 与 ISCC 是两个阶段**，
         中间那几分钟改的 docs / example.yaml 照样进包，而 build_info 仍写着 clean。

    查不到 git 或读不到 build_info 一律**拒发**（fail-closed）：失败时默认放行的闸门
    比没有闸门更糟，它让人以为查过了。

    2026-10-04 加第四条：包里要有 `tools/verify_dist.py` 写的检查戳，结果是通过、
    而且与这个包的 build_info 和 ERPF.exe 对得上（判据在 `verify_dist.stamp_problems`）。
    """
    reasons: list[str] = []
    v = variant or VARIANTS["win10"]
    # 每个变体读**自己那份**产物的 build_info（Win7 版在 dist/ERPF-win7）——
    # 读错一份就会拿另一个变体的构建状态给这个包背书（2026-09-09）
    info_path = ROOT / "dist" / v.dist_name / "_internal" / "build_info.json"
    info: dict = {}
    if not info_path.is_file():
        reasons.append(f"找不到构建信息 {info_path.name}——这个包不是当前 ERPF.spec 打的，"
                       "或者 dist 已被清掉。请重新构建一次。")
    else:
        try:
            info = json.loads(info_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            reasons.append(f"构建信息读不出来（{exc.__class__.__name__}），无法确认这个包干不干净。")
    if info and not info.get("clean"):
        reasons.append("构建那一刻工作树不干净：包里可能夹带了没提交的改动"
                       f"（构建于 {info.get('built_at') or '时间未知'}）。")
    # 第五条（2026-10-11）：build_info 里写了 `variant` 的（新 spec 会写），必须就是要发的这个变体。
    # 发 Win10 却拿到 Win7 的包（或反过来），更新清单会把另一套系统的安装包指给每一台机器。
    # 老包没有这一格照旧放行（不拿新规矩拦旧产物）。
    built_variant = str(info.get("variant") or "").strip() if info else ""
    if built_variant and built_variant != v.key:
        reasons.append(f"构建信息里写的变体是「{built_variant}」，而这次要发的是「{v.key}」——"
                       "拿错包了（dist 里那份不是这个变体的），请重新构建这个变体。")
    if info:
        # 第四条（2026-10-04）：这个包过了 tools/verify_dist.py（模板、密钥、冻结自检、DLL 闭包），
        # 而且过的就是眼前这个包。只在构建脚本里调一次会被手工 / 并行发版绕过去，所以在这里认戳。
        reasons += stamp_reasons(v)
    try:
        head_now = _git("rev-parse", "--short", "HEAD")
        dirty_now = _git("status", "--porcelain")
    except Exception as exc:  # noqa: BLE001 - git 不在 PATH / 不是仓库 / 超时
        reasons.append(f"查不到 git 状态（{exc.__class__.__name__}），无法确认包与代码对得上。")
    else:
        head_built = str(info.get("git_head") or "")
        if head_built and head_now != head_built:
            reasons.append(f"构建时的提交是 {head_built}，现在已经是 {head_now}——"
                           "构建之后又提交过，包和代码对不上了，请重新构建。")
        if dirty_now:
            # 把挡路的文件原样列出来（2026-09-08）：`git status --short` 会把任何未跟踪
            # 又没被忽略的文件都算进去——临时笔记、编辑器备份、随手下载的样例都算。
            # 只说「树不干净」，第一个撞上的人得自己猜是哪个文件，所以这里逐行打出来。
            entries = dirty_now.splitlines()
            shown = "；".join(e.strip() for e in entries[:20])
            more = f"，另有 {len(entries) - 20} 处" if len(entries) > 20 else ""
            reasons.append(f"现在工作树里还有 {len(entries)} 处未提交改动：{shown}{more}。"
                           "（PyInstaller 与 Inno Setup 是两个阶段，中间改的文档与模板也会进包；"
                           "临时文件也算——提交、还原或删掉它即可。）")
    return (not reasons), reasons


def _passes_publish_gate(variant: "Variant | None" = None, allow_dirty: "bool | None" = None) -> bool:
    """闸门判定 + 中文说明。放行返回 True；拒发时已经把理由打完了。

    `--allow-dirty` 是逃生口：放行，但把问题原样打出来并追加进 dist_installer/publish.log
    ——逃生口用过这件事本身不许无痕。
    它放不过第四条（发布前检查戳，见 `stamp_reasons`）。
    """
    ok, reasons = check_build_is_publishable(variant)
    if ok:
        return True
    print("[发布] 这个包不能发给客户：")
    for line in reasons:
        print(f"[发布]   - {line}")
    if not ("--allow-dirty" in sys.argv if allow_dirty is None else allow_dirty):
        print("[发布] 已停下，什么都没上传。先提交或还原改动、重新构建一次再发。")
        print("[发布] 确实要强行发布（例如临时给人验一个包），显式加 --allow-dirty 重跑。")
        return False
    hard = stamp_reasons(variant)
    if hard:
        print("[发布] 已停下，什么都没上传：--allow-dirty 放不过「发布前检查」这一条——")
        for line in hard:
            print(f"[发布]   - {line}")
        return False
    print("[发布] !! 已用 --allow-dirty 强行放行，上面这些问题原样带进了这次发布 !!")
    try:
        (ROOT / "dist_installer").mkdir(parents=True, exist_ok=True)
        with open(ROOT / "dist_installer" / "publish.log", "a", encoding="utf-8") as f:
            f.write(f"{datetime.now().isoformat(timespec='seconds')}\t--allow-dirty\t"
                    + " | ".join(reasons) + "\n")
    except OSError as exc:      # 记不成日志不该反过来拦住已经决定要发的动作
        print(f"[发布] （这次强发没能记进 publish.log：{exc}）")
    return True


_NOTES_DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")


def release_notes_check(version: str) -> tuple[bool, str, str]:
    """更新公告（2026-12-07 用户：「每一次发版都必须在标题栏右上角发布更新公告」）：这一版在 `config/prompt_release_notes.md`
    里有一节、日期写好了（不是「待发」）、至少一条。回 (过没过, 不过的原因, 这一节的纯文字——更新清单 notes 的缺省)。"""
    from bll import release_notes

    sec = release_notes.section_for(version)
    if sec is None:
        return False, (f"更新公告（config/prompt_release_notes.md）里没有 {version} 这一节："
                       "每次发版都要先在最上面写这一版的公告"), ""
    if not _NOTES_DATE_RE.fullmatch(sec.date or ""):
        return False, (f"更新公告里 {version} 那一节的日期写的是「{sec.date or '空'}」："
                       "发版那一笔改成北京时间 YYYY-MM-DD"), ""
    if not sec.lines:
        return False, f"更新公告里 {version} 那一节一条都没写", ""
    return True, "", release_notes.as_text([sec])


def _passes_notes_gate(version: str) -> tuple[bool, str]:
    """更新公告闸门：回 (过没过, 这一节的纯文字)。不过就把原因打出来；`--allow-dirty` 放不过这一条（用户要求每次发版都写）。"""
    ok, why, text = release_notes_check(version)
    if not ok:
        print(f"[发布] 这个版本不能发：{why}。")
        print("[发布] 已停下，什么都没上传。")
    return ok, text


def _passes_eval_gate(allow_stale: bool = False) -> bool:
    """评测闸门（2026-11-08，`tools/eval_gate.py`）：转格式那一层改过之后得拿有人工真值的几份单据真跑过一遍才许发。
    不过就把理由打出来；`--allow-stale-eval` 是逃生口——放行，但追加进 publish.log（用过这件事不许无痕）。"""
    from tools import eval_gate

    ok, reasons = eval_gate.check()
    if ok:
        return True
    print("[发布] 评测闸门不通过：")
    for line in reasons:
        print(f"[发布]   - {line}")
    if not allow_stale:
        print("[发布] 已停下，什么都没上传。跑一遍 " + eval_gate.HOW_TO_RUN + " 再发；"
              "确实只改了界面、要跳过这一道，显式加 --allow-stale-eval 重跑。")
        return False
    print("[发布] !! 已用 --allow-stale-eval 跳过评测闸门，上面这些问题原样带进了这次发布 !!")
    try:
        (ROOT / "dist_installer").mkdir(parents=True, exist_ok=True)
        with open(ROOT / "dist_installer" / "publish.log", "a", encoding="utf-8") as f:
            f.write(f"{datetime.now().isoformat(timespec='seconds')}\t--allow-stale-eval\t" + " | ".join(reasons) + "\n")
    except OSError as exc:
        print(f"[发布] （这次跳过评测闸门没能记进 publish.log：{exc}）")
    return True


def build_parser():
    """命令行参数（2026-10-04 加）。原先一个参数都不认：`--help` 也好、打错一个字母也好，
    统统照常往服务器发（0.8.0 发版记录里有人拿 --help 探参数，靠脏树闸门才没发出去）。"""
    import argparse

    p = argparse.ArgumentParser(
        prog="publish_release.py",
        allow_abbrev=False,  # `--pr` 不许被认成 --prune、`--a` 不许被认成 --allow-dirty
        description="把 dist_installer 里当前版本的安装包发到云服务器下载页。"
                    "构建（build_installer.bat / tools\\build_win7.ps1）不会自动发布，发布只走这一条命令。")
    p.add_argument("--win7", action="store_true", help="发 Win7 那份（缺省发 Win10 那份）")
    p.add_argument("--dry-run", action="store_true",
                   help="只看：查闸门、算 SHA-256、说要传什么，不连服务器、不打 zip、不上传")
    p.add_argument("--allow-dirty", action="store_true",
                   help="闸门不过也强行发（会记进 dist_installer\\publish.log）")
    p.add_argument("--allow-stale-eval", action="store_true",
                   help="跳过评测闸门（tools/eval_gate.py：转格式那一层改过之后要重跑 measure_doc_fill）；用过会记进 publish.log")
    p.add_argument("--prune", action="store_true", help="发完顺手清掉这个变体在服务器上多余的旧包")
    p.add_argument("--notes", default="",
                   help="写进更新清单 notes 的话（缺省取 config/prompt_release_notes.md 里这一版那一节）")
    return p


def parse_args(argv: "list[str] | None" = None):
    """解析参数；认不出的参数返回 (None, 那几个参数)——**认不出就什么都不做**，不猜意思。"""
    args, unknown = build_parser().parse_known_args(sys.argv[1:] if argv is None else argv)
    return (None, unknown) if unknown else (args, [])


def main(argv: "list[str] | None" = None) -> int:
    args, unknown = parse_args(argv)
    if args is None:
        print(f"[发布] 不认识的参数：{' '.join(unknown)}。什么都没做；看用法加 --help。")
        return 2

    from bll import clock
    from bll.config import load_paths_config
    from bll.version import VERSION

    cfg = load_paths_config() or {}
    web = cfg.get("web_release") or {}
    web_ready = all(str(web.get(k) or "").strip()
                    for k in ("ssh_target", "remote_dir"))

    if not web_ready:
        print("[发布] 没有配置发布目标（config/paths.yaml 的 web_release），跳过发布。")
        print("[发布] 填好 ssh_target / remote_dir 再重跑本脚本，下载页就会自动拿到新版。")
        return 0

    # 发哪个变体：默认 Win10（历史行为一字不变），`--win7` 发 Win7 那份。
    # 2026-09-09 用户「做一个 win7 能用的版本发布网上，win10 版本不变」——所以这是两次
    # 独立的发布，各自过各自的闸门，谁也不覆盖谁的文件。
    variant = VARIANTS["win7"] if args.win7 else VARIANTS["win10"]
    setup = ROOT / "dist_installer" / variant.setup_name(VERSION)
    if not setup.is_file():
        print(f"[发布] 找不到当前版本的安装包：{setup}")
        if variant.key == "win7":
            print("[发布] 先跑 tools\\build_win7.ps1，再用 ISCC 编译 installer\\erpf_win7.iss。")
        else:
            print("[发布] 先跑 build_installer.bat；若版本号刚改过，确认 erpf.iss 已同步。")
        return 1

    # 闸门放在这里：**确实有东西要发**才查（没配发布目标时上面已经如实跳过、什么都不会发出去，
    # 那种情况下拦一道只会吵人）。
    if args.dry_run:
        return _dry_run(web, setup, variant, notes=args.notes)
    # 更新公告（2026-12-07）：这一版没写公告就不发；更新清单的 notes 缺省取这一节
    notes_ok, notes_text = _passes_notes_gate(VERSION)
    if not notes_ok:
        return 1
    notes = args.notes or notes_text
    if not _passes_publish_gate(variant, allow_dirty=args.allow_dirty):
        return 1
    # 评测闸门（2026-11-08）：转格式那一层改过之后得真跑过有人工真值的几份单据；`--allow-stale-eval` 放得过、会留痕
    if not _passes_eval_gate(allow_stale=args.allow_stale_eval):
        return 1

    # 签名私钥（2026-10-11）：**上传任何东西之前**先确认它在、读得出。没有就停——传上去的包
    # 没有验得过的清单，每台机器的自动更新都会白跑一趟；`--allow-dirty` 也放不过这一条。
    key_pem, why = load_signing_key(web)
    if key_pem is None:
        print(f"[发布] 这个版本不能发：{why}")
        print("[发布] 已停下，什么都没上传。")
        return 1

    # 下载页与版本清单上的「发布时间」是给厂里人看的，走北京时间（bll/clock.py，
    # 2026-09-11 用户「走北京时间就行」）。这台发布机若不在北京，本机时间写上去会差半天。
    now = clock.now()
    sha = hashlib.sha256(setup.read_bytes()).hexdigest()
    manifest = build_manifest(VERSION, setup.name, sha, now, variant)
    try:
        zip_path = build_zip(setup, manifest, variant)
    except OSError as exc:
        print(f"[发布] zip 备份包没打成（{exc}），本次只发 exe。")
        zip_path = None

    # 签名并用程序里的公钥反验（还在本机，一个字节都没传）。验不过就停，理由见 signed_update_doc。
    payload = build_update_manifest(VERSION, variant, setup.name, setup.stat().st_size, sha, now,
                                    notes=notes)
    update_doc, why = signed_update_doc(payload, key_pem)
    if update_doc is None:
        print(f"[发布] 这个版本不能发：{why}")
        print("[发布] 已停下，什么都没上传。")
        return 1

    return _publish_web(web, setup, manifest,
                        _page_for_all_variants(VERSION, now, variant, zip_path, web),
                        zip_path, variant, prune=args.prune, update_doc=update_doc)


def _dry_run(web: dict, setup: Path, variant: Variant, notes: str = "") -> int:
    """`--dry-run`：只在本机查和算，**一个网络连接都不开**——不问服务器另一个变体的事实、
    不打 zip、不 scp。返回码与真发时闸门那一步一致：闸门不过返回 1。

    2026-10-11 起顺手把更新清单写到安装包旁边（`dist_installer/ERPF-latest{后缀}.json`）并说签没签上：
    有私钥就签、再用程序里的公钥验一遍；没有私钥就写一份没签名的（`sig` 空着）并说真发会在哪里停。
    返回码**不**因此变（闸门那一步说了算）——它只是预览，真发那一步自己会停。"""
    from bll import clock  # noqa: PLC0415
    from bll.version import VERSION  # noqa: PLC0415

    ok, reasons = check_build_is_publishable(variant)
    sha = hashlib.sha256(setup.read_bytes()).hexdigest()
    print(f"[发布] 只看不发（--dry-run）：{variant.title} 那份")
    print(f"[发布]   安装包：{setup.name}（{setup.stat().st_size / 1048576:.1f} MB）")
    print(f"[发布]   SHA-256：{sha}")
    print(f"[发布]   会传到：{web.get('ssh_target')}:{str(web.get('remote_dir')).rstrip('/')}/"
          f"（带版本号包、zip、版本清单、下载页；恒定名 {variant.latest} 指向它；"
          f"最后传更新清单 {variant.manifest_json}）")
    if ok:
        print("[发布]   闸门：通过")
    else:
        print("[发布]   闸门：不通过——")
        for line in reasons:
            print(f"[发布]     - {line}")
    # 评测闸门（2026-11-08）也在这里看一眼：不过只说，返回码照旧由上面那道闸门定（真发那一步才拦）
    from tools import eval_gate  # noqa: PLC0415

    eval_ok, eval_reasons = eval_gate.check()
    if eval_ok:
        print("[发布]   评测闸门：通过")
    else:
        print("[发布]   评测闸门：不通过（真发时会停，--allow-stale-eval 放得过）——")
        for line in eval_reasons:
            print(f"[发布]     - {line}")
    # 更新公告（2026-12-07）：只说，返回码照旧由上面那道闸门定（真发那一步才拦）；notes 缺省取这一节
    notes_ok, notes_why, notes_text = release_notes_check(VERSION)
    print("[发布]   更新公告：" + ("这一版有一节" if notes_ok else f"不通过（真发时会停）——{notes_why}"))
    notes = notes or notes_text

    payload = build_update_manifest(VERSION, variant, setup.name, setup.stat().st_size, sha,
                                    clock.now(), notes=notes)
    key_pem, why = load_signing_key(web)
    doc = None
    if key_pem is not None:
        doc, why = signed_update_doc(payload, key_pem)
    if doc is None:
        doc = {"payload": payload, "sig": "", "key_id": ""}
    out = setup.parent / variant.manifest_json
    try:
        out.write_text(update_manifest_text(doc), encoding="utf-8")
        where = str(out)
    except OSError as exc:
        where = f"没写成（{exc.__class__.__name__}）"
    if doc.get("sig"):
        print(f"[发布]   更新清单：已签名（key_id {doc['key_id']}，用程序里的公钥验过）→ {where}")
    else:
        print(f"[发布]   更新清单：没签名（sig 空着）→ {where}")
        print(f"[发布]   真发时会在上传之前停下：{why}")
    print("[发布] 没有连服务器、没有打 zip、没有上传。")
    return 0 if ok else 1


def _remote_facts(cfg: dict, v: Variant) -> dict | None:
    """问服务器要**另一个变体**当前挂着的那份包的大小与 SHA-256。取不到返回 None。

    2026-09-09 审出来的：原先两张卡都拿**本机** `dist_installer/` 现算。发 `--win7` 时
    这等于用本机文件去描述服务器上那份 Win10 包——换一台机器发、或清过 dist_installer，
    Win10 那张卡就会整个消失（页面上再也找不到 Win10 的下载入口），或者更糟：本机那份
    与服务器上挂着的不是同一次构建，页面写出一个对不上的哈希。
    页面描述的是**服务器上的东西**，就该以服务器为准。
    """
    remote = str(cfg.get("remote_dir") or "").rstrip("/")
    target = str(cfg.get("ssh_target") or "")
    if not remote or not target:
        return None
    # 连**版本号与发布时间**一起要（2026-09-11 修）：只要大小与哈希是不够的——
    # 卡片上的版本、时间、「带版本号包」的文件名原先全按**本次发布**写，于是发 Win10 0.6.0
    # 那一刻，Win7 那张卡被写成「0.6.0 · 22:41 · ERPF-Setup-0.6.0-win7.exe」，
    # 而服务器上挂着的其实是 0.5.9 那份，那个带版本号的链接直接 404。
    # 服务器上的清单里本来就写着真话，读它就是了。
    cmd = ["ssh", *_ssh_base(cfg), target,
           f"cd {remote} && stat -c%s {v.latest} && sha256sum {v.latest} | cut -d' ' -f1"
           f" && (test -f {v.latest_zip} && echo zip || echo nozip)"
           f" && (cat '{v.manifest}' 2>/dev/null || true)"]
    try:
        # **必须显式 utf-8**：清单里是中文（「版本：0.5.9」），Windows 上 text=True 走的是
        # 本地 GBK，一解码就炸 → 整个函数返回 None → 另一张卡直接从页面上消失。
        # 2026-09-11 实发时踩到：Win7 用户在下载页上找不到任何入口。同文件的 `_git()`
        # 早就为同一个原因写了 encoding="utf-8"，这里漏了。
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=120)
    except Exception:  # noqa: BLE001 - 连不上就退回本机那份，下面会说
        return None
    if r.returncode != 0:
        return None
    lines = [x.strip() for x in (r.stdout or "").splitlines() if x.strip()]
    if len(lines) < 3 or not lines[0].isdigit() or len(lines[1]) != 64:
        return None
    facts = {"size": int(lines[0]), "sha": lines[1], "zip": lines[2] == "zip"}
    # 清单读得到就按它写版本与时间；读不到就**不填**，卡片那边退回本次发布的值并照旧
    # （缺值宁可退回也不编，铁律 3）。
    for line in lines[3:]:
        if line.startswith("版本：") and not facts.get("version"):
            facts["version"] = line.split("：", 1)[1].strip()
        elif line.startswith("发布时间：") and not facts.get("published"):
            facts["published"] = line.split("：", 1)[1].strip()[:16]
    return facts


def _page_for_all_variants(version: str, now: datetime, publishing: Variant,
                           zip_path: Path | None, cfg: dict) -> str:
    """出一张**同时列两个变体**的下载页。

    - **正在发的那个变体**：facts 取本机刚打的那份（马上就要传上去，就是它）。
    - **另一个变体**：先问服务器上现在挂着的那份（页面描述的是服务器上的东西，
      以服务器为准）；连不上服务器时退回本机 `dist_installer/` 里那份并明说。
    - 两条都拿不到就**不出那张卡**，绝不写一个猜来的哈希（铁律 3）——
      但会**大声提醒**：另一张卡消失意味着那个系统的用户在页面上找不到下载入口。
    """
    cards = []
    for v in (VARIANTS["win10"], VARIANTS["win7"]):
        exe = ROOT / "dist_installer" / v.setup_name(version)
        if v.key == publishing.key:
            if not exe.is_file():
                continue                      # 调用方已经拦过，走不到这里
            cards.append((v, {"size": exe.stat().st_size,
                              "sha": hashlib.sha256(exe.read_bytes()).hexdigest(),
                              "zip": zip_path is not None}))
            continue

        facts = _remote_facts(cfg, v)
        if facts is not None:
            print(f"[发布] 「{v.title}」那张卡按**服务器上现挂的** {v.latest} 写"
                  f"（{facts['size'] / 1048576:.1f} MB）。")
            cards.append((v, facts))
            continue
        if exe.is_file():
            print(f"[发布] 问不到服务器上的 {v.latest}，「{v.title}」那张卡改用本机"
                  f" {exe.name} 现算——请发完核对页面上的 SHA-256 与服务器一致。")
            cards.append((v, {"size": exe.stat().st_size,
                              "sha": hashlib.sha256(exe.read_bytes()).hexdigest(),
                              "zip": exe.with_suffix(".zip").is_file()}))
            continue
        print(f"[发布] !! 服务器上问不到、本机也没有 {v.setup_name(version)}，"
              f"下载页上**不会有「{v.title}」的下载入口** !!")
        print(f"[发布]    用那个系统的人会找不到包。要么先把 {exe.name} 放回"
              f" dist_installer\\，要么发完手工确认页面。")
    return build_download_page(version, now, cards)


if __name__ == "__main__":
    sys.exit(main())
