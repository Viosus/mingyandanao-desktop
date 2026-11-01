# -*- coding: utf-8 -*-
"""网页版每日备份（2026-10-27 网页版第 8 期，`web/server/backup.py`）与发网页版时带上的那几份东西。

- 备份只收按人存的那几样与 web.yaml，不收交上来还没用的、Excel 工作副本、核对框的硬链接、临时文件，**不收会话表**（登录令牌）；
- 传到本厂私有桶 `erpf/web-backup/<公司>/<北京日期>.tgz`，删掉留存天数之前的；包太大不传、不截断；
- `publish_web.sh` 打包的清单里有服务端 import 的每一份 activity 模块、两份手册与 deploy 目录（DEPLOY.md 照它拷单元文件）。
"""

from __future__ import annotations

import io
import re
import sys
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from web.server import backup  # noqa: E402


class FakeOss:
    def __init__(self, fail_put: bool = False) -> None:
        self.put: dict[str, bytes] = {}
        self.deleted: list[str] = []
        self.fail_put = fail_put

    def put_object(self, key, data, *, content_type=None, progress=None):
        if self.fail_put:
            raise OSError("网络断了")
        self.put[key] = data

    def delete_object(self, key):
        self.deleted.append(key)


def _seed(root: Path) -> None:
    web = root / "web"
    person = web / "users" / "jxqc_czzs_ab12"
    for rel, text in (("prefs.json", "{}"), ("todos.json", "[]"), ("onboarding.json", '{"seen":[]}'),
                      ("staged/x/a.pdf", "pdf"), ("excel/1/b.xlsx", "x"), ("check_files/9/c.xls", "c"),
                      ("chat_sessions.json.123.tmp", "t")):
        path = person / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    (web / "web.yaml").write_text("backup:\n  keep_days: 7\n", encoding="utf-8")
    (web / "sessions.sqlite").write_bytes(b"SQLite format 3\x00secret-tokens")


def _names(data: bytes) -> set[str]:
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
        return set(tar.getnames())


def test_the_archive_keeps_what_people_left_and_nothing_else(tmp_path):
    _seed(tmp_path)
    data, n = backup.build_archive(tmp_path)
    names = _names(data)
    assert names == {"web/web.yaml", "web/users/jxqc_czzs_ab12/prefs.json", "web/users/jxqc_czzs_ab12/todos.json",
                     "web/users/jxqc_czzs_ab12/onboarding.json"}
    assert n == 4
    assert not any("sessions" in x for x in names), "会话表里是登录令牌，绝不进备份"


def test_run_uploads_today_and_prunes_old_days(tmp_path):
    from bll.clock import today_str

    _seed(tmp_path)
    fake = FakeOss()
    ok, line = backup.run(tmp_path, "jxqc", client=fake,
                          settings={"backup": {"enabled": True, "keep_days": 7, "max_mb": 200}})
    key = f"erpf/web-backup/jxqc/{today_str()}.tgz"
    assert ok and list(fake.put) == [key]
    assert line.startswith("已备份 4 份文件") and key in line
    assert len(fake.deleted) == backup.PRUNE_LOOKBACK
    assert all(k.startswith("erpf/web-backup/jxqc/") and k != key for k in fake.deleted)
    assert sorted(fake.deleted)[-1] < key, "只删留存天数之前的"


def test_too_big_or_unreachable_does_not_upload(tmp_path):
    _seed(tmp_path)
    big = tmp_path / "web" / "users" / "jxqc_czzs_ab12" / "huge.json"
    import os

    big.write_bytes(os.urandom(2 * 1024 * 1024))
    fake = FakeOss()
    ok, line = backup.run(tmp_path, "jxqc", client=fake, settings={"backup": {"enabled": True, "keep_days": 14, "max_mb": 1}})
    assert not ok and not fake.put and "超过上限 1 MB" in line
    down = FakeOss(fail_put=True)
    ok, line = backup.run(tmp_path, "jxqc", client=down, settings={"backup": {"enabled": True, "keep_days": 14, "max_mb": 50}})
    assert not ok and line.startswith("备份没传上去：") and not down.deleted
    ok, line = backup.run(tmp_path, "jxqc", client=FakeOss(), settings={"backup": {"enabled": False}})
    assert ok and line == "备份关着，没有备份。"
    ok, line = backup.run(tmp_path, "", client=FakeOss(), settings={"backup": {"enabled": True}})
    assert not ok


def test_settings_default_has_the_backup_section():
    from web.server import settings

    got = settings.normalize({"backup": {"keep_days": 0, "max_mb": "x", "enabled": "no"}})["backup"]
    assert got == {"enabled": True, "keep_days": 1, "max_mb": 200}
    assert settings.normalize({"backup": {"enabled": False}})["backup"]["enabled"] is False


def test_publish_web_ships_what_the_server_imports():
    script = (ROOT / "web" / "deploy" / "publish_web.sh").read_text(encoding="utf-8")
    archive = script.split("git archive --format=tar HEAD", 1)[1].split("| tar", 1)[0]
    imported = set()
    for f in (ROOT / "web" / "server").rglob("*.py"):
        for m in re.finditer(r"from activity\.(\w+) import|import activity\.(\w+)", f.read_text(encoding="utf-8")):
            imported.add(m.group(1) or m.group(2))
    missing = sorted(name for name in imported if f"activity/{name}.py" not in archive)
    assert not missing, f"网页版服务端 import 了这几份，publish_web.sh 没带：{missing}"
    for need in ('"docs/使用手册.md"', '"docs/使用手册_网页版.md"', "web/deploy"):
        assert need in archive, f"publish_web.sh 没带 {need}"
    assert '"$LOCAL/docs"' in script and '"$LOCAL/web/deploy"' in script
    # 单据版式模板（2026-11-01）：不带的话网页上厂里每一种版式都「找不到版式模板」
    assert " templates " in archive and '"$LOCAL/templates"' in script
    assert "\r\n" not in (ROOT / "web" / "deploy" / "publish_web.sh").read_bytes().decode("utf-8")
