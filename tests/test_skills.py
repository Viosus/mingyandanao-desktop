"""skill 库表与 md 生成器（用户反馈第 13、14 条的数据层）。

锁四件事：
1. 状态流转：pending → confirmed；改过退回 pending（改过的内容没人看过，
   不能顶着「已确认」继续约束 AI）；
2. 只有 confirmed 进提示词（global 恒拼 + 当前阶段；维护会话拼全册）；
3. md 是**单向产物**：文件头有「手改会被覆盖」的告示，`{{include:}}` 引用
   各阶段文件（第 14 条原话「用引用进行嵌套」）；
4. `{{include:}}` 的三道防线：路径穿越、循环引用、悬空引用，全部中文报错。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.skills import render, store  # noqa: E402
from bll.store import db  # noqa: E402


@pytest.fixture
def conn(tmp_path):
    c = db.connect(str(tmp_path / "erpf.db"))
    yield c
    c.close()


# ---------------------------------------------------------------- 增删改查

def test_add_lands_as_pending(conn) -> None:
    created, said = store.add_entry(conn, "check", "核对", "复尺要置顶",
                                    "有复尺备注的单子必须先提醒复尺",
                                    source_ref="session:1/turn:3")
    assert created and "待确认" in said
    row = conn.execute("SELECT * FROM skill_entries").fetchone()
    assert row["status"] == "pending" and row["source_ref"] == "session:1/turn:3"


def test_duplicate_counts_instead_of_duplicating(conn) -> None:
    store.add_entry(conn, "check", "核对", "复尺要置顶", "正文")
    created, said = store.add_entry(conn, "check", "核对", "复尺要置顶", "另一个正文")
    assert not created and "已经有了" in said
    assert conn.execute("SELECT COUNT(*) FROM skill_entries").fetchone()[0] == 1
    assert conn.execute("SELECT seen_count FROM skill_entries").fetchone()[0] == 2


def test_invalid_stage_is_rejected_with_the_roster(conn) -> None:
    created, said = store.add_entry(conn, "shipping", "x", "标题", "正文")
    assert not created and "不是有效的阶段" in said and "check" in said


def test_empty_body_is_rejected(conn) -> None:
    created, said = store.add_entry(conn, "global", "", "只有标题", "  ")
    assert not created and "正文" in said


def test_update_falls_back_to_pending(conn) -> None:
    """改过的规矩退回待确认——没人看过的内容不能约束 AI。"""
    store.add_entry(conn, "check", "核对", "标题", "正文", status="confirmed")
    eid = conn.execute("SELECT id FROM skill_entries").fetchone()[0]
    changed, said = store.update_entry(conn, eid, body="改过的正文")
    assert changed and "待确认" in said
    assert conn.execute("SELECT status FROM skill_entries").fetchone()[0] == "pending"


def test_confirm_sets_timestamp(conn) -> None:
    store.add_entry(conn, "check", "", "标题", "正文")
    eid = conn.execute("SELECT id FROM skill_entries").fetchone()[0]
    store.confirm_entries(conn, [eid])
    row = conn.execute("SELECT status, confirmed_at FROM skill_entries").fetchone()
    assert row["status"] == "confirmed" and row["confirmed_at"]


# ---------------------------------------------------------------- 进提示词的口径

def test_only_confirmed_reaches_the_prompt(conn) -> None:
    store.add_entry(conn, "check", "", "待确认的", "正文A")
    store.add_entry(conn, "check", "", "已确认的", "正文B", status="confirmed")
    store.add_entry(conn, "global", "", "全局的", "正文C", status="confirmed")
    store.add_entry(conn, "deliver", "", "别的阶段的", "正文D", status="confirmed")

    got = [e["title"] for e in store.confirmed_for_prompt(conn, "check")]
    assert "已确认的" in got and "全局的" in got
    assert "待确认的" not in got, "pending 的条目进了提示词——口径 2 破了"
    assert "别的阶段的" not in got

    all_got = [e["title"] for e in store.confirmed_for_prompt(conn, "all")]
    assert "别的阶段的" in all_got


def test_prompt_carries_skills(conn, tmp_path, monkeypatch) -> None:
    """端到端：确认过的规矩要真的出现在 system 消息里。"""
    from bll.ai.chat_service import build_system_prompt

    store.add_entry(conn, "global", "读图", "负色号是关闭层",
                    "图层颜色为负数表示该层被关闭，不参与提取", status="confirmed")
    prompt, fell_back = build_system_prompt(conn, "check", "normal")
    assert "负色号是关闭层" in prompt
    assert "【本厂的规矩" in prompt
    # 硬规矩无条件在（提示词被覆盖也删不掉的那三条）
    assert "绝不编数" in prompt
    assert "【以下三条永远有效" in prompt
    assert "绝不凭记忆编造" in prompt and "不许绕过确认卡片" in prompt
    # 2026-09-11 用户拍板：检索那条从**代码层硬约束**降级为提示词里的软约束
    # （原话「硬约束太消耗 token 和时间」）。所以它不该再出现在这三条里——
    # 「说没有之前先查一次」现在只写在 config/prompt_chat.md 的铁律八。
    assert "检索无果才能说没有" not in prompt


def test_maintenance_prompt_gets_the_whole_book(conn) -> None:
    from bll.ai.chat_service import build_system_prompt

    store.add_entry(conn, "deliver", "", "交付阶段的", "正文", status="confirmed")
    normal, _ = build_system_prompt(conn, "check", "normal")
    maint, _ = build_system_prompt(conn, "check", "maintenance")
    assert "交付阶段的" not in normal
    assert "交付阶段的" in maint
    assert "维护模式" in maint


# ---------------------------------------------------------------- md 生成

@pytest.fixture
def skills_dir(tmp_path, monkeypatch):
    import bll.skills.render as render_mod

    target = tmp_path / "skills"
    monkeypatch.setattr(render_mod, "skills_root", lambda: target)
    return target


def test_generate_writes_index_and_stage_files(conn, skills_dir) -> None:
    store.add_entry(conn, "check", "核对", "复尺置顶", "有复尺备注必须先提醒",
                    status="confirmed", source_ref="session:2/turn:5")
    files, said = render.generate(conn)
    names = {f.name for f in files}
    assert "00-总则.md" in names
    assert any("核对" in n for n in names), f"没有核对阶段的文件:{names}"
    assert "已生成" in said

    index = (skills_dir / "00-总则.md").read_text(encoding="utf-8")
    assert "{{include:" in index, "总则没有用引用嵌套(第 14 条)"
    # 阶段文件里有条目原文与追溯信息
    stage_file = next(f for f in files if "核对" in f.name)
    text = stage_file.read_text(encoding="utf-8")
    assert "复尺置顶" in text and "session:2/turn:5" in text


def test_generated_files_carry_the_overwrite_notice(conn, skills_dir) -> None:
    """每份 md 的头部都要有「手改会被覆盖」的告示——库是真值源。"""
    files, _ = render.generate(conn)
    for f in files:
        head = f.read_text(encoding="utf-8")[:200]
        assert "手改会在下次生成时被覆盖" in head, f"{f.name} 没有告示"


def test_generate_is_idempotent_and_overwrites(conn, skills_dir) -> None:
    render.generate(conn)
    victim = skills_dir / "00-总则.md"
    victim.write_text("手改的内容", encoding="utf-8")
    render.generate(conn)
    assert "手改的内容" not in victim.read_text(encoding="utf-8"), \
        "手改的 md 没被覆盖——那它就成了第二个真值源"


def test_expand_includes_resolves_stage_files(conn, skills_dir) -> None:
    store.add_entry(conn, "check", "", "规矩甲", "正文甲", status="confirmed")
    render.generate(conn)
    index = (skills_dir / "00-总则.md").read_text(encoding="utf-8")
    full = render.expand_includes(index, skills_dir)
    assert "规矩甲" in full and "{{include:" not in full


# ---------------------------------------------------------------- include 防线

def test_include_rejects_path_traversal(tmp_path) -> None:
    """`..` 与绝对路径都出不了 skills 目录——resolve 后判 is_relative_to。"""
    base = tmp_path / "skills"
    base.mkdir()
    (tmp_path / "secret.md").write_text("库外的东西", encoding="utf-8")
    with pytest.raises(ValueError, match="目录外"):
        render.expand_includes("{{include: ../secret.md}}", base)


def test_include_rejects_cycles(tmp_path) -> None:
    base = tmp_path / "skills"
    base.mkdir()
    (base / "a.md").write_text("{{include: b.md}}", encoding="utf-8")
    (base / "b.md").write_text("{{include: a.md}}", encoding="utf-8")
    with pytest.raises(ValueError, match="循环引用|嵌套超过"):
        render.expand_includes("{{include: a.md}}", base)


def test_include_reports_missing_file(tmp_path) -> None:
    base = tmp_path / "skills"
    base.mkdir()
    with pytest.raises(ValueError, match="不存在"):
        render.expand_includes("{{include: 没有的.md}}", base)


def test_skills_root_is_fixed_and_does_not_mkdir(tmp_path, monkeypatch) -> None:
    """只显示路径不建目录——设置页 refresh 不该在数据盘上留空目录。
    且 2026-09-15 起 `paths.yaml` 的 skills_root 不再认（用户「指向本地目录的配置全不留」）。"""
    import bll.config as cfg_mod

    monkeypatch.setattr(cfg_mod, "load_app_config", lambda: {"data_root": str(tmp_path / "data")})
    monkeypatch.setattr(cfg_mod, "load_paths_config",
                        lambda: {"skills_root": str(tmp_path / "不该被认的")})
    p = render.skills_root()
    assert p == tmp_path / "data" / "skills"
    assert not p.exists() and not (tmp_path / "不该被认的").exists()


# ---------------------------------------------------------------- 名册一致性

def test_stage_roster_comes_from_stages_module() -> None:
    """阶段名册只有 stages.py 一份——skill 侧是推导不是另抄。"""
    from bll.workflow.stages import STAGE_ORDER

    assert store.VALID_STAGES == (*STAGE_ORDER, "global")
