"""更新公告（2026-12-07，`bll/release_notes.py`）。

用户原话：「每一次发版都必须在标题栏右上角发布更新公告，公告的更新要写进配置文件。」拍板：更新后第一次打开弹一次，之后键上挂红点。

钉住的：
- 随包那一份（`config/prompt_release_notes.md`）读得出、每一节标题像样、不带象形字符（铁律 5）；
- 谁看过按机器 + 账号记：新装的机器不弹、升级上来的弹一次、看过就不再弹、别人的记录不动；`AUTO` 关着什么都不做；
- 代码层缺省与 ui.example.yaml 逐格相等；
- 发版脚本：这一版没有一节、日期还是「待发」、一条都没写——拒发；`--allow-dirty` 放不过；notes 缺省取这一节。

ui.yaml 落在 conftest 给的临时配置目录，数据盘根落临时目录，凭证路径指到 tmp——绝不碰真数据盘。
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest
import yaml

from bll import config as cfg_mod
from bll import release_notes as rn

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "tools") not in sys.path:
    sys.path.insert(0, str(ROOT / "tools"))

SAMPLE = """# 注释不摆出来
# 写法：一版一节「## 版本（日期）」

## 1.31.0（2026-12-20）
- 第三条
- 第四条

## 1.30.0（2026-12-08）
- 第一条
  - 第二条（缩进的也算一条）

## 1.29.0
- 老的一版
"""


def _read_json(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


@pytest.fixture(autouse=True)
def _credential_in_tmp(tmp_path, monkeypatch) -> Path:
    from bll.auth import service

    cred = tmp_path / "auth" / "credential.json"
    monkeypatch.setattr(service, "credential_path", lambda cfg=None: cred)
    monkeypatch.setattr(service, "read_credential", lambda cfg=None: _read_json(cred))
    return cred


@pytest.fixture
def auto_on(monkeypatch):
    monkeypatch.setattr(rn, "AUTO", True)


def _saved() -> dict:
    data = yaml.safe_load((cfg_mod.user_config_dir() / "ui.yaml").read_text(encoding="utf-8")) or {}
    return data[rn.SECTION]


# ================================================================ 读法

def test_sections_are_split_by_version_headings_and_comments_are_dropped() -> None:
    got = rn.parse(SAMPLE)
    assert [s.version for s in got] == ["1.31.0", "1.30.0", "1.29.0"]
    assert got[0].heading == "1.31.0（2026-12-20）" and got[0].lines == ("第三条", "第四条")
    assert got[1].lines == ("第一条", "第二条（缩进的也算一条）")
    assert got[2].heading == "1.29.0" and got[2].date == ""
    assert "注释" not in rn.as_text(got)


def test_the_shipped_notes_parse_and_stay_plain_text() -> None:
    sections = rn.read()
    assert sections, "随包那一份要读得出至少一节"
    assert rn.shipped_path().name == rn.NOTES_FILE and rn.NOTES_FILE.startswith("prompt_")
    from bll.update.versions import is_newer

    for prev, nxt in zip(sections, sections[1:]):
        assert is_newer(prev.version, nxt.version), "最新的在最上面"
    pictographs = re.compile("[\U0001F000-\U0001FAFF←-⇿■-◿☀-➿]")
    for s in sections:
        assert s.lines, f"{s.version} 一条都没写"
        assert s.date == "待发" or re.fullmatch(r"\d{4}-\d{2}-\d{2}", s.date), s.heading
        for line in s.lines:
            assert not pictographs.search(line), line
            assert "**" not in line and "`" not in line, "不许 Markdown 记号（铁律 5）"


def test_sections_newer_than_this_version_are_not_shown() -> None:
    got = rn.parse(SAMPLE)
    assert [s.version for s in rn.shown_sections(sections=got, version="1.30.0")] == ["1.30.0", "1.29.0"]
    assert rn.section_for("1.30.0", got).lines[0] == "第一条"
    assert rn.section_for("9.9.9", got) is None


# ================================================================ 谁看过

def test_auto_off_never_pops_and_never_writes() -> None:
    assert rn.AUTO is False, "conftest 会话级关着"
    assert rn.unseen("zhang", sections=rn.parse(SAMPLE), version="1.31.0") == []
    assert rn.mark_seen("zhang") is False and rn.mark_machine() == ""
    assert not (cfg_mod.user_config_dir() / "ui.yaml").exists()


def test_a_fresh_install_does_not_pop(auto_on) -> None:
    said = rn.mark_machine()
    assert "新装" in said
    assert _saved() == {"baseline": rn.current_version(), "seen": {}}
    this_one = [rn.Section(rn.current_version(), "2026-12-08", ("这一版的一条",))]
    assert rn.unseen("zhang", sections=this_one, version=rn.current_version()) == [], "新装的那一版不弹"
    # 之后升了一版：这一版那一节没看过
    later = rn.unseen("zhang", sections=[rn.Section("99.0.0", "2099-01-01", ("新的一条",))], version="99.0.0")
    assert [s.version for s in later] == ["99.0.0"]
    assert rn.mark_machine() == "", "第二次启动什么都不做"


def test_an_upgraded_machine_pops_once_per_user(auto_on, tmp_path) -> None:
    (cfg_mod.user_config_dir() / "ui.yaml").write_text("theme: light\n", encoding="utf-8")    # 用过的机器
    assert "升级" in rn.mark_machine()
    assert _saved() == {"baseline": "", "seen": {}}
    sections = rn.parse(SAMPLE)
    assert [s.version for s in rn.unseen("zhang", sections=sections, version="1.30.0")] == ["1.30.0", "1.29.0"]
    assert rn.mark_seen("zhang", "1.30.0")
    assert rn.unseen("zhang", sections=sections, version="1.30.0") == []
    assert [s.version for s in rn.unseen("li", sections=sections, version="1.30.0")] == ["1.30.0", "1.29.0"], \
        "按账号记：别人照旧要看"
    assert [s.version for s in rn.unseen("zhang", sections=sections, version="1.31.0")] == ["1.31.0"], \
        "再升一版只看新的那一节"
    assert rn.mark_seen("zhang", "1.29.0") and _saved()["seen"]["zhang"] == "1.30.0", "不往回记"


def test_the_code_default_matches_the_template() -> None:
    tpl = yaml.safe_load((ROOT / "config" / "ui.example.yaml").read_text(encoding="utf-8"))
    assert tpl[rn.SECTION] == rn.RELEASE_NOTES_DEFAULT


# ================================================================ 发版闸门

def test_publish_refuses_without_a_section_or_with_a_pending_date(monkeypatch, tmp_path, capsys) -> None:
    import publish_release as pr

    monkeypatch.setattr(rn, "read", lambda path=None: rn.parse(SAMPLE.replace("1.31.0（2026-12-20）", "1.31.0（待发）")))
    ok, why, _text = pr.release_notes_check("9.9.9")
    assert not ok and "没有 9.9.9 这一节" in why
    ok, why, _text = pr.release_notes_check("1.31.0")
    assert not ok and "待发" in why
    ok, why, text = pr.release_notes_check("1.30.0")
    assert ok and why == "" and text.startswith("1.30.0（2026-12-08）") and "第一条" in text
    assert pr._passes_notes_gate("9.9.9") == (False, "")                         # noqa: SLF001
    assert "什么都没上传" in capsys.readouterr().out


def test_allow_dirty_cannot_skip_the_notes_gate(monkeypatch, tmp_path, capsys) -> None:
    import bll.config
    import publish_release as pr

    setup = tmp_path / "dist_installer" / pr.VARIANTS["win10"].setup_name("9.9.9")
    setup.parent.mkdir()
    setup.write_bytes(b"not a real installer")
    monkeypatch.setattr(bll.config, "load_paths_config",
                        lambda: {"web_release": {"ssh_target": "root@example", "remote_dir": "/srv/erpf"}})
    monkeypatch.setattr(pr, "ROOT", tmp_path)
    monkeypatch.setattr("bll.version.VERSION", "9.9.9")
    monkeypatch.setattr(pr, "check_build_is_publishable", lambda *_a, **_k: (True, []))
    monkeypatch.setattr(pr, "_publish_web", lambda *a, **k: pytest.fail("不该走到上传"))
    assert pr.main(["--allow-dirty"]) == 1
    assert "更新公告" in capsys.readouterr().out
