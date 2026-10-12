"""自动更新的三步：查 → 下 → 准备装（2026-10-11 用户「写一个自动更新的功能，让客户不要每次都重新下我们的最新应用」）。

- `check()`：按自己的变体去下载页取签过名的清单（`client`）、验签（`manifest.verify`）、核变体、核字段、比版本
  （`versions.is_newer`，严格大于）。每一步没过都回一句人话（铁律 6 / 12：只说结果与原因）；上屏的话都在这个模块，
  登在 `tests/test_no_hints_ui.BLL_MESSAGE_MODULES` 里。
- `download_update()`：下到 `<data_root>/cache/updates/<file>`，大小与哈希都对才算下好；上次下过没装的那份还在、哈希对就不再下。
- `plan_install()`：交出关程序之后装的那条命令（`launcher.plan`），起不起由 `main._run_event_loop` 在等完所有线程之后定。
- `can_install()`：只有冻结包才装；源码运行只查、只显示。
- `AUTO`：真正启动那条路为 True；测试与自检关掉（conftest 会话级、`main._isolate_db_for_selftest`），关着时控制器不起定时器。

清单里 `file` 必须像 `ERPF-Setup-<版本><后缀>.exe`（`_FILE_RE`）：别的名字一律不收——它会拼进下载地址、落到数据盘上。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from bll.update import client, manifest, variant as variant_mod, versions

#: 真正启动那条路为 True；测试与自检关掉
AUTO = True
_FILE_RE = re.compile(r"^ERPF-Setup-\d[0-9A-Za-z.]*(-win7)?\.exe$")
_HEX64 = re.compile(r"^[0-9a-f]{64}$")

SAID_BAD_SIG = "服务器上的版本信息签名验不过，没有更新。"
SAID_SOURCE_RUN = "源码运行，不装新版本。"


@dataclass
class UpdateInfo:
    version: str
    file: str
    size: int
    sha256: str
    url: str
    variant: str
    published_at: str = ""
    notes: str = ""


def current_version() -> str:
    from bll.version import VERSION

    return VERSION


def said_latest(version: str | None = None) -> str:
    return f"已是最新版本 {version or current_version()}。"


def check(variant: str | None = None, *, transport=None, cfg: dict | None = None,
          auth_cfg: dict | None = None) -> tuple:
    """看服务器上有没有比本机新的版本。返回 (UpdateInfo, "有新版本 X。") 或 (None, 一句原因)。
    `cfg` 是 update 段（测试用），`auth_cfg` 是账号配置（测试用），`transport` 只给测试注。"""
    from bll.update.config import settings

    conf = settings(cfg)
    want_variant = str(variant or variant_mod.current())
    url, why = client.manifest_url(want_variant, cfg=auth_cfg)
    if not url:
        return None, why
    doc, why = client.fetch_manifest(url, timeout_s=conf["timeout_s"], transport=transport)
    if doc is None:
        return None, why
    payload, why = manifest.verify(doc)
    if payload is None:
        return None, f"{SAID_BAD_SIG}（{why}）"
    got_variant = str(payload.get("variant") or "").strip()
    if got_variant != want_variant:
        return None, f"服务器上的版本信息是给另一种安装包的（{got_variant or '未写'}），没有更新。"
    version = str(payload.get("version") or "").strip()
    file_name = str(payload.get("file") or "").strip()
    sha = str(payload.get("sha256") or "").strip().lower()
    try:
        size = int(payload.get("size") or 0)
    except (TypeError, ValueError):
        size = 0
    if not version or not _FILE_RE.match(file_name) or not _HEX64.match(sha) or size <= 0:
        return None, "服务器上的版本信息缺字段或不合规，没有更新。"
    local = current_version()
    if not versions.is_newer(version, local):
        return None, said_latest(local)
    info = UpdateInfo(version=version, file=file_name, size=size, sha256=sha,
                      url=client.file_url(url, file_name), variant=got_variant,
                      published_at=str(payload.get("published_at") or ""), notes=str(payload.get("notes") or ""))
    return info, f"有新版本 {version}。"


def can_install() -> tuple:
    """(能不能装, 不能时的原因)。只有冻结包才装。"""
    if not variant_mod.is_frozen():
        return False, SAID_SOURCE_RUN
    return True, ""


def download_update(info: UpdateInfo, *, report=None, should_stop=None, transport=None,
                    dir_: Path | None = None) -> tuple:
    """把这一版下到 `<data_root>/cache/updates/`。返回 (路径, "") 或 (None, 原因)。"""
    dir_ = Path(dir_) if dir_ is not None else client.updates_dir()
    dest = dir_ / info.file
    if client.file_matches(dest, size=info.size, sha256=info.sha256):
        if report is not None:
            report(info.size, info.size, info.file)
        return dest, ""
    return client.download(info.url, dest, size=info.size, sha256=info.sha256, report=report,
                           should_stop=should_stop, transport=transport)


def plan_install(setup_path: Path) -> tuple:
    """关程序之后怎么装：(命令行, 工作目录)。不起进程。"""
    from bll.update import launcher

    return launcher.plan(Path(setup_path))


def cleanup_old(dir_: Path | None = None) -> int:
    """删掉下载目录里不比本机新的安装包与半截文件（上次更新留下的）。返回删了几份。"""
    dir_ = Path(dir_) if dir_ is not None else client.updates_dir()
    if not dir_.is_dir():
        return 0
    local = current_version()
    n = 0
    for p in dir_.iterdir():
        name = p.name
        if name.endswith(".part") or (name.startswith("ERPF-Setup-") and name.endswith(".exe")
                                      and not versions.is_newer(name[len("ERPF-Setup-"):], local)):
            try:
                p.unlink()
                n += 1
            except OSError:
                pass
    return n
