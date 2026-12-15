"""发版链复核修正（2026-10-04，W19 复核）：逃生口放不过检查戳、检查之后包被动过就不认、
参数不许按前缀猜。

零联网：上传那一步换成记录器，git 换成桩。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools import publish_release as pr  # noqa: E402
from tools import verify_dist as vd  # noqa: E402
from tests.every_row import every_row

_WEB = {"ssh_target": "root@example", "remote_dir": "/srv/erpf", "public_url": "http://example/erpf/"}
_FAKE_KEY = "sk-" + "0123456789abcdef" * 2


def _all_ok() -> dict:
    return {k: "ok" for k in ("build_info", "templates", "secrets", "selftest", "dll_closure")}


def _fake_built(root: Path, variant: str = "win10") -> Path:
    dist = root / "dist" / vd.VARIANT_DIST[variant]
    (dist / "_internal" / "config").mkdir(parents=True)
    (dist / "_internal" / "build_info.json").write_text(
        json.dumps({"version": "9.9.9", "built_at": "2026-10-04T12:00:00", "git_head": "abc1234",
                    "clean": True}), encoding="utf-8")
    (dist / "_internal" / "config" / "llm.example.yaml").write_text(
        "api_key: TODO(plant)\n" + "#" * 80 + "\n", encoding="utf-8")
    (dist / "ERPF.exe").write_bytes(b"fake exe")
    return dist


@pytest.fixture
def dirty_tree(tmp_path, monkeypatch):
    """HEAD 一致、但工作树脏：这正是 --allow-dirty 该放过的那一类。"""
    monkeypatch.setattr(pr, "ROOT", tmp_path)
    monkeypatch.setattr(pr, "_git", lambda *a: "abc1234" if a[0] == "rev-parse" else " M notes.txt")
    return tmp_path


# ---------------------------------------------------------------- 逃生口放不过检查戳

def test_allow_dirty_still_passes_a_dirty_tree_with_a_good_stamp(dirty_tree) -> None:
    dist = _fake_built(dirty_tree)
    vd.write_stamp(dist, vd.make_stamp(dist, "win10", [], _all_ok()))
    assert not pr._passes_publish_gate(pr.VARIANTS["win10"], allow_dirty=False)
    assert pr._passes_publish_gate(pr.VARIANTS["win10"], allow_dirty=True)


def test_allow_dirty_cannot_publish_a_failed_stamp(dirty_tree, capsys) -> None:
    dist = _fake_built(dirty_tree)
    vd.write_stamp(dist, vd.make_stamp(dist, "win10", ["secrets"], dict(_all_ok(), secrets="fail")))
    assert not pr._passes_publish_gate(pr.VARIANTS["win10"], allow_dirty=True)
    out = capsys.readouterr().out
    assert "什么都没上传" in out and "secrets" in out
    assert not (dirty_tree / "dist_installer" / "publish.log").exists(), "没放行就不该记成强发"


def test_allow_dirty_cannot_publish_an_unverified_dist(dirty_tree) -> None:
    _fake_built(dirty_tree)
    assert not pr._passes_publish_gate(pr.VARIANTS["win10"], allow_dirty=True)


def test_allow_dirty_cannot_publish_an_incomplete_stamp(dirty_tree) -> None:
    dist = _fake_built(dirty_tree)
    vd.write_stamp(dist, vd.make_stamp(dist, "win10", [], dict(_all_ok(), selftest="skipped")))
    assert not pr._passes_publish_gate(pr.VARIANTS["win10"], allow_dirty=True)


def test_main_with_allow_dirty_uploads_nothing_when_the_stamp_failed(dirty_tree, monkeypatch, capsys) -> None:
    import bll.config

    dist = _fake_built(dirty_tree)
    vd.write_stamp(dist, vd.make_stamp(dist, "win10", ["selftest"], dict(_all_ok(), selftest="fail")))
    setup = dirty_tree / "dist_installer" / "ERPF-Setup-9.9.9.exe"
    setup.parent.mkdir()
    setup.write_bytes(b"not a real installer")
    monkeypatch.setattr(bll.config, "load_paths_config", lambda: {"web_release": dict(_WEB)})
    monkeypatch.setattr("bll.version.VERSION", "9.9.9")
    calls: list = []
    monkeypatch.setattr(pr, "_publish_web", lambda *a, **k: (calls.append(a), 0)[1])
    monkeypatch.setattr(pr, "_page_for_all_variants", lambda *a, **k: "<html></html>")
    assert pr.main(["--allow-dirty"]) == 1
    assert not calls, "检查戳没过，--allow-dirty 也不许走到上传"
    assert not setup.with_suffix(".zip").exists()


# ---------------------------------------------------------------- 检查之后包被动过

def _verified(tmp_path: Path) -> Path:
    dist = _fake_built(tmp_path)
    vd.write_stamp(dist, vd.make_stamp(dist, "win10", [], _all_ok()))
    assert vd.stamp_problems(dist) == []
    return dist


def test_a_real_config_added_after_verification_is_caught(tmp_path) -> None:
    dist = _verified(tmp_path)
    (dist / "_internal" / "config" / "app.yaml").write_text('data_root: "C:/tmp"\n', encoding="utf-8")
    reasons = vd.stamp_problems(dist)
    assert any("app.yaml" in r for r in reasons), reasons
    assert any("文件清单" in r for r in reasons), reasons


def test_a_key_planted_after_verification_is_caught(tmp_path) -> None:
    dist = _verified(tmp_path)
    notes = dist / "_internal" / "somepkg" / "notes.txt"
    notes.parent.mkdir()
    notes.write_text(f"key = {_FAKE_KEY}\n", encoding="utf-8")
    reasons = vd.stamp_problems(dist)
    assert any("_internal/somepkg/notes.txt" in r for r in reasons), reasons


def test_a_key_swapped_into_an_existing_file_of_the_same_size_is_caught(tmp_path) -> None:
    """文件清单只认路径与大小；同大小换内容靠发布时重扫 key 兜住。"""
    dist = _verified(tmp_path)
    tpl = dist / "_internal" / "config" / "llm.example.yaml"
    size = tpl.stat().st_size
    planted = f"k: {_FAKE_KEY}"
    tpl.write_text(planted[:size].ljust(size), encoding="utf-8")
    assert tpl.stat().st_size == size
    assert _FAKE_KEY in tpl.read_text(encoding="utf-8")
    reasons = vd.stamp_problems(dist)
    assert not any("文件清单" in r for r in reasons), "大小没变，清单那条看不出来"
    assert any("key" in r and "llm.example.yaml" in r for r in reasons), reasons


def test_a_removed_file_after_verification_is_caught(tmp_path) -> None:
    dist = _verified(tmp_path)
    (dist / "_internal" / "config" / "llm.example.yaml").unlink()
    assert any("文件清单" in r for r in vd.stamp_problems(dist))


def test_the_stamp_itself_is_not_part_of_the_manifest(tmp_path) -> None:
    """重跑 verify_dist 会重写戳；戳自己的大小变了不该让清单对不上。"""
    dist = _verified(tmp_path)
    before = vd.manifest_sha256(dist)
    (dist / "_internal" / vd.STAMP_NAME).write_text("{}" + " " * 500, encoding="utf-8")
    assert vd.manifest_sha256(dist) == before


# ---------------------------------------------------------------- 参数不按前缀猜

@every_row("arg", ["--pr", "--prune-", "--a", "--allow", "--w", "--dry"])
def test_publish_release_does_not_expand_abbreviations(arg, monkeypatch, capsys) -> None:
    import bll.config

    monkeypatch.setattr(bll.config, "load_paths_config",
                        lambda: (_ for _ in ()).throw(AssertionError("缩写不该被认成参数")))
    assert pr.main([arg]) == 2


@every_row("arg", ["--w", "--b", "--dry"])
def test_publish_resume_does_not_expand_abbreviations(arg) -> None:
    sys.path.insert(0, str(ROOT / "tools"))
    import publish_resume

    assert publish_resume.main([arg]) == 2


def test_verify_dist_does_not_expand_abbreviations() -> None:
    with pytest.raises(SystemExit) as exc:
        vd.build_parser().parse_args(["--no"])
    assert exc.value.code == 2
