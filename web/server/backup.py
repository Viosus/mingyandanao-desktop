"""网页版服务器上按人存的那几样每天备份一份到本厂私有桶（2026-10-27 网页版第 8 期）。

`python -m web.server.backup`，由 systemd 定时器 `brain-web-backup@<公司>.timer` 每天跑一次（`web/deploy/`）。

**备份什么**：`<data_root>/web/users/` 下每个人自己的东西（外观、手写待办、对话名单、本会话文件名单、新手引导看过没有、
头像以外的那几份 json）和 `<data_root>/web/web.yaml`。**不备份**：
- `staged/`（交上来还没用的文件，24 小时就扫掉）、`excel/`（Excel 页的工作副本，存了就回传云端）、`check_files/`（核对框按原名挂的
  硬链接，本体是云端文件的缓存）、`*.tmp`——都是能重新取回来的东西；
- 会话表 `web/sessions.sqlite`：里面是登录令牌，**绝不往桶里放**；丢了大家重新登录一次就是；
- 订单、文件、核对记录：在公司数据库与云端，管理员另有备份；导出的单据登记成文件、本来就上云。
- 服务的日志在 journald 里（systemd），不在数据盘上。

**放哪**：本厂私有桶（`config/oss.yaml`，与文件同一个桶）的 `erpf/web-backup/<公司>/<北京日期>.tgz`；同一天跑两次后一次盖掉前一次。
留 `backup.keep_days` 天：每次传完删掉 keep_days 天之前那几天的（往前看 `PRUNE_LOOKBACK` 天，删一个不存在的对象 OSS 也回成功）。
打出来的包超过 `backup.max_mb` 就不传、说原因（**不截断**：少了一半的备份比没有备份更容易让人以为数据在）。
结果一行记进 `<data_root>/web/backup.log`（北京时间），失败退出码 1，systemd 看得到。
"""

from __future__ import annotations

import io
import os
import sys
import tarfile
from datetime import timedelta
from pathlib import Path

#: 不进备份的目录名（每个人目录下的那一层）
SKIP_DIRS = frozenset({"staged", "excel", "check_files"})
#: 桶里放哪：erpf/web-backup/<公司>/<日期>.tgz
KEY_PREFIX = "erpf/web-backup"
#: 删旧的时候往前看几天（错过了几天没跑，那几天之前的照样删得到）
PRUNE_LOOKBACK = 31
LOG_NAME = "backup.log"


def _skip(rel: Path) -> bool:
    parts = rel.parts
    if not parts:
        return False
    if len(parts) >= 2 and parts[1] in SKIP_DIRS:      # users/<人>/staged/...
        return True
    return rel.name.endswith(".tmp")


def build_archive(data_root: Path) -> tuple[bytes, int]:
    """打包：(tgz 字节, 收进去几份文件)。目录不在就是 0 份。"""
    root = Path(data_root) / "web"
    users = root / "users"
    buf = io.BytesIO()
    n = 0
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        conf = root / "web.yaml"
        if conf.is_file():
            tar.add(conf, arcname="web/web.yaml", recursive=False)
            n += 1
        # 2026-11-09 安全评估：web/ 或 users/ 本身被换成符号链接（进程被攻破后它写得了自己的数据盘根）的，一份都不收——
        # 原先 rglob 会顺着链接走进别处（别家的私有配置），把那里的文件打包传进本厂的桶
        if users.is_dir() and not users.is_symlink() and not root.is_symlink():
            base = users.resolve()
            for path in sorted(users.rglob("*")):
                rel = path.relative_to(users)
                if _skip(rel) or path.is_symlink() or not path.is_file():
                    continue
                try:
                    inside = path.resolve().is_relative_to(base)
                except OSError:
                    inside = False
                if not inside:
                    continue
                try:
                    tar.add(path, arcname=f"web/users/{rel.as_posix()}", recursive=False)
                except OSError:
                    continue          # 正被别的进程换着的那一份（原子替换的那一瞬）这次不收
                n += 1
    return buf.getvalue(), n


def object_key(company: str, day: str) -> str:
    return f"{KEY_PREFIX}/{company}/{day}.tgz"


def _log(data_root: Path, line: str) -> None:
    from bll.clock import now_str

    try:
        path = Path(data_root) / "web" / LOG_NAME
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as f:
            f.write(f"{now_str()} {line}\n")
    except OSError:
        pass


def run(data_root: Path, company: str, *, client=None, settings: dict | None = None) -> tuple[bool, str]:
    """打包、上传、删旧的。回 (成没成, 那一句)。`client` 给测试换成假的。"""
    from bll.clock import today_str
    from bll.errtext import said
    from web.server import settings as settings_mod

    conf = (settings or settings_mod.load()).get("backup", {})
    if not conf.get("enabled", True):
        return True, "备份关着，没有备份。"
    if not company:
        return False, "没有给公司标识，没有备份。"
    if client is None:
        from bll.store import oss

        client = oss.load_client()
        if client is None:
            return False, "云存储还没配好，没有备份。"
    data, n = build_archive(data_root)
    limit = int(conf.get("max_mb", 200)) * 1024 * 1024
    if len(data) > limit:
        return False, f"备份包 {len(data) / 1024 / 1024:.1f} MB，超过上限 {conf.get('max_mb')} MB，没有传。"
    day = today_str()
    key = object_key(company, day)
    try:
        client.put_object(key, data, content_type="application/gzip")
    except OSError as exc:
        return False, f"备份没传上去：{said(exc)}"
    from bll.clock import now

    keep = int(conf.get("keep_days", 14))
    today = now().date()
    for back in range(keep, keep + PRUNE_LOOKBACK):
        old = (today - timedelta(days=back)).strftime("%Y-%m-%d")
        try:
            client.delete_object(object_key(company, old))
        except OSError:
            continue          # 删不掉的旧备份下次再删；这一次已经传上去了
    return True, f"已备份 {n} 份文件（{len(data) / 1024:.0f} KB）到 {key}。"


def main(argv: list[str] | None = None) -> int:
    from web.server.boot import configure_process

    root = configure_process()
    company = os.environ.get("ERPF_WEB_COMPANY", "").strip()
    ok, line = run(root, company)
    _log(root, line)
    print(line)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
