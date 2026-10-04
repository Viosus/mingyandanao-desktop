# -*- coding: utf-8 -*-
"""旧的转换规则迁移与导入（2026-10-04 用户拍板四条都按推荐；审计 s4 / 序号撞号 / s1 边角，评审「没有只查不交」
「启动与登录后迁移可能同时跑」）。

锁住的（`bll/knowledge/migrate_rules.py` + 生成器 `tools/make_legacy_rule_hashes.py` + 知识库「AI 规矩」页签）：
- **按位置认出厂那一条要过一道**：标题和那个位置出厂过的某一版逐字相同、或正文相似度过半才用随包 slug；
  序号撞号的新规则另起 slug（审计实跑：「送货地址照原件抄」挂到了 fmt-delivery-date 上）；用了随包 slug 的，
  来历写「确认后会接替随程序发的「…」」；
- 生成器跑两遍逐字相同、与仓库里那一份相同，`SHIPPED` 一个指纹都没变，生成的模块里不写某一家厂的名字；
- 旧格式认得出（旧规则窗导出的、数据盘原样、记事本另存的 GBK），公司知识的导出文件不算；
- **从文件导入先预检、不落库**：会交哪几条、几条出厂原样 / 库里已有 / 之前被驳回过、程序查出的两个版本、
  假 AI 查出的冲突；预检前后库里一行不变；人点「交上去」才交，交上去的和 `run` 逐条相同；
- 驳回过的提议别的电脑再迁不再交；#8 被改过正文时第二台交成 -2、程序认出是两个版本；
- 单机时迁过、后来连公司库：从最新的留底再走一遍计划（库里已有的跳过），只走一次；老标记按人记过的不重读；
- 来历带电脑名；进程内一把锁：两条线程同时迁只交一遍；
- 设置页登录成功就在后台跑一次 `startup.warm`（不用重启）；
- 离屏：「AI 规矩」页签导入旧文件弹预检窗（不 exec 时按没交算），「公司知识」页签不收；
  本机还留着没迁的旧文件，「AI 规矩」页签状态行写一句。
库是临时 SQLite，数据盘 config 是临时目录，身份用 monkeypatch 钉住，模型全是假的。
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from bll.auth import caps  # noqa: E402
from bll.auth.service import Identity  # noqa: E402
from bll.knowledge import conflicts, migrate_rules, store, versions  # noqa: E402
from bll.knowledge.model import Page  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
S = "fmt-product-config-full-name"
T = "玻璃配置写全称，不照抄简写"
_REAL_CFG = {"text": {"model": "qwen3.8-max", "api_key": "x", "base_url": "https://example"}}

# ---------------------------------------------------------------- 随程序发过的原文（507e364 那一版，逐字）

#: common 三（出厂原样）
SAN = ("三、玻璃配置（`product_config`）写全称，不照抄简写。\n\n"
       "- 只做下面这张对照表上列到的改写，**表上没有的写法一个字都不动**：\n"
       "  - 厚度数字后面补「mm」：`15超白钢` → `15mm超白钢`\n"
       "  - 结尾或加号前的单字「钢」写成「钢化」：`15mm超白钢` → `15mm超白钢化`\n"
       "- 数字、层数、顺序、加号、括号里的东西一律原样，`+18Ar暖边(结)+` 一个字符都不许动。\n"
       "- 依据：同一单，原件写 `15超白钢+18Ar暖边(结)+15超白钢`，人工开出去的合同写\n"
       "  `15mm超白钢化+18Ar暖边(结)+15mm超白钢化`。样本 1 份。\n\n")
#: common 六（出厂原样）
LIU = ("六、`delivery_date`（交货时间）原件没写就填 null，**不要自己往后数日子**。\n"
       "原件没写而这一单是中空玻璃的，程序会按本厂资料里配的天数补上并在提示里说明\n"
       "（本厂资料 `company.yaml` 的 `contract_wording.insulated_lead_days`；没配就不补）。\n\n")
#: 标题没动、正文改过的 common 三（#8 那种）
SAN_EDITED = SAN.replace("- 数字、层数、顺序、加号、括号里的东西一律原样，",
                         "- 产品名称也写全称，例如「6mm白玻钢化」；数字、层数、顺序、加号、括号里的东西一律原样，")
#: 标题改过、正文几乎没动的 common 三
SAN_RETITLED = SAN.replace("三、玻璃配置（`product_config`）写全称，不照抄简写。", "三、玻璃配置全称写法")
#: 自己写的一条（#9 那种）
NINE = "八、加工要求规则按此顺序\n\n- 切割：底单有要求就写进合同；\n- 磨边：精磨四边。\n\n"
#: 序号撞号：删过两条之后「新增一条」起出来的「六、」
COLLIDE = "六、送货地址照原件抄\n\n- 原件写了送货地址就抄进加工要求最后一行。\n\n"

HEAD = "# 单据格式细节（喂给 qwen 的知识库）\n\n---\n\n"


def doc(*common: str, contract: str = "", order: str = "") -> str:
    text = HEAD + "## common 每种单据都适用\n\n" + "".join(common)
    if contract:
        text += "## contract 加工承揽合同\n\n" + contract
    if order:
        text += "## order 订单\n\n" + order
    return text


def exported(text: str, who: str = "czzhy") -> str:
    """旧规则窗「导出给别人」的那一种：开头一行来历注释，正文逐字。"""
    head = json.dumps({"from": who, "at": "2026-09-20 10:00:00", "name": "prompt_doc_format.md"},
                      ensure_ascii=False)
    return f"<!-- erpf-rules {head} -->\n{text}"


A_TEXT = doc(SAN_EDITED, LIU, NINE)

# ---------------------------------------------------------------- 夹具


def _who(*granted, username="czzhy", via="cloud"):
    return Identity(username, "basic", via, "jxqc", caps=tuple(granted))


@pytest.fixture
def conn(tmp_path):
    from bll.store import db

    c = db.connect(tmp_path / "company.db")
    yield c
    c.close()


@pytest.fixture
def as_user(monkeypatch):
    def use(ident):
        monkeypatch.setattr(caps, "_identity", lambda ident_=None: ident_ if ident_ is not None else ident)
        monkeypatch.setattr("bll.knowledge.sources.current_owner_name", lambda: ident.username)
    monkeypatch.setattr("bll.auth.service.display_name", lambda cfg=None: "张浩雨")
    return use


@pytest.fixture(autouse=True)
def _fresh_process(monkeypatch):
    """进程内「迁成过」名册每条用例从空开始（真程序里一个进程一份）；电脑名钉住。"""
    monkeypatch.setattr(migrate_rules, "_RAN", set())
    monkeypatch.setattr(migrate_rules.socket, "gethostname", lambda: "PC-ZHY-2")


def machine(monkeypatch, tmp_path, name: str, text: str | None = None) -> Path:
    """一台电脑的数据盘 config 目录（放进去一份旧规则）。"""
    cfg = tmp_path / f"{name}_config"
    cfg.mkdir(exist_ok=True)
    if text is not None:
        (cfg / migrate_rules.LEGACY_NAME).write_text(text, encoding="utf-8")
    monkeypatch.setattr(migrate_rules, "_config_dir", lambda: cfg)
    return cfg


def rows(conn) -> list:
    return [store.row_to_page(r) for r in conn.execute("SELECT * FROM knowledge_pages ORDER BY id")]


def row(conn, pid):
    got = conn.execute("SELECT * FROM knowledge_pages WHERE id = ?", (pid,)).fetchone()
    return store.row_to_page(got) if got is not None else None


def count(conn, table: str) -> int:
    return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


def shipped(slug: str) -> Page:
    from bll.knowledge.sources import load_shipped

    pages, _ = load_shipped()
    return next(p for p in pages if p.slug == slug)


# ---------------------------------------------------------------- 按位置认出厂那一条要过一道（修补第 4 条）

def test_a_new_rule_that_collides_with_a_shipped_ordinal_gets_its_own_slug() -> None:
    """旧规则窗删过「一之二」「五」再新增一条，序号起成「六、」——不许挂到 fmt-delivery-date 上。"""
    got = migrate_rules.plan([("本机", doc(LIU, COLLIDE))], known=migrate_rules_shipped(), existing=set())
    assert got.unchanged == 1, "原来那条「六」是出厂原样"
    assert [p.slug for p in got.pages] == ["送货地址照原件抄"]
    assert "接替" not in got.pages[0].source_ref


def migrate_rules_shipped():
    from bll.knowledge.legacy_rule_hashes import SHIPPED

    return SHIPPED


def test_an_edited_shipped_rule_keeps_the_shipped_slug_and_says_what_it_replaces() -> None:
    got = migrate_rules.plan([("本机", doc(SAN_EDITED))], known=migrate_rules_shipped(), existing=set())
    page = got.pages[0]
    assert page.slug == S and page.title == "玻璃配置（product_config）写全称，不照抄简写"
    assert f"确认后会接替随程序发的「{T}」" in page.source_ref, page.source_ref


def test_a_retitled_shipped_rule_is_still_recognised_by_its_body() -> None:
    entry = migrate_rules.entries_of(doc(SAN_RETITLED))[0]
    from bll.knowledge.legacy_rule_hashes import LEGACY_BODIES

    assert migrate_rules.body_similarity(entry.text, LEGACY_BODIES[("common", "三")]) > 0.5
    assert migrate_rules.legacy_slug(entry) == S
    other = migrate_rules.entries_of(doc("三、玻璃标签贴在室内面\n\n- 标签一律贴室内面，别贴室外面。\n\n"))[0]
    assert migrate_rules.legacy_slug(other) == "", "标题对不上、正文也不像：另起 slug"


def test_every_shipped_version_still_maps_to_its_slug() -> None:
    """git 里出厂过的每一版，每一条按位置认都还认得出（标题指纹对得上）。"""
    versions_ = _shipped_versions()
    for _sha, text in versions_:
        for entry in migrate_rules.entries_of(text):
            assert migrate_rules.legacy_slug(entry) == migrate_rules.LEGACY_SLUGS.get(entry.key, ""), entry.key


def _shipped_versions():
    try:
        from tools.make_legacy_rule_hashes import _versions

        got = _versions()
    except (OSError, subprocess.CalledProcessError) as exc:      # 没有 git / 不是仓库（Win7 那份同步副本）
        pytest.skip(f"读不到 git 历史：{exc}")
    if not got:
        pytest.skip("git 历史里没有旧规则文件")
    return got


def test_the_generator_is_stable_and_matches_the_module_in_the_repo() -> None:
    from bll.knowledge import legacy_rule_hashes
    from tools.make_legacy_rule_hashes import OUT, render

    got = _shipped_versions()
    first, second = render(got), render(got)
    assert first == second, "跑两遍逐字相同"
    on_disk = OUT.read_text(encoding="utf-8").replace("\r\n", "\n")
    assert first == on_disk, "仓库里那一份就是生成器现在的产物（改了生成器要重跑一遍）"
    assert len(legacy_rule_hashes.SHIPPED) == 24, "出厂指纹一个都没变（已经装出去的 0.11～0.12 拿它认过出厂原样）"
    assert {"0098213154f3ac4219eb6dd224835c8776dda3a3",
            "f9b7ae199e17ea74d2d3bd9da9410f3b7a3353c9"} <= legacy_rule_hashes.SHIPPED
    for word in ("锦绣", "沐鑫", "格拉斯", "冠鲁", "jxqc"):
        assert word not in on_disk, f"随包的模块里不写某一家厂的东西：{word}"


# ---------------------------------------------------------------- 旧格式认不认得

def test_old_rule_files_are_recognised_and_knowledge_exports_are_not() -> None:
    from bll.knowledge.pagefile import export_text

    assert migrate_rules.looks_legacy(A_TEXT), "数据盘那份原样"
    assert migrate_rules.looks_legacy(exported(A_TEXT)), "旧规则窗导出的"
    assert migrate_rules.looks_legacy("﻿" + exported(A_TEXT)), "记事本另存的带 BOM"
    body, meta, tagged = migrate_rules.split_header(exported(A_TEXT))
    assert tagged and meta["from"] == "czzhy" and body == A_TEXT
    kb = export_text([Page(slug="red-stamp", title="红章对照", body="章上写简称时照这张表写全称。",
                           feature="format", kind="profile", status="confirmed")], who="czzhy")
    assert not migrate_rules.looks_legacy(kb), "公司知识的导出文件不是旧规则"
    assert not migrate_rules.looks_legacy("## common 节名\n- 适用：转格式\n- 类型：规矩\n正文\n"), \
        "节下面紧跟标签行的是公司知识的写法"
    assert not migrate_rules.looks_legacy("# 随便一份 md\n\n## 说明\n\n一、第一条\n")
    assert migrate_rules.legacy_text_of(exported(A_TEXT).encode("gbk")) == exported(A_TEXT), \
        "记事本存成 ANSI（GBK）的也认得出"
    assert migrate_rules.legacy_text_of(b"\x00\x01binary") is None


# ---------------------------------------------------------------- 从文件导入：先预检、不落库

def test_the_preview_writes_nothing(conn, as_user) -> None:
    as_user(_who())
    _add(conn, S, T, "补 mm、钢写成钢化。")
    before = (count(conn, "knowledge_pages"), count(conn, "change_log"))
    seen: list = []
    got = migrate_rules.preview_legacy(conn, exported(A_TEXT), origin="由 李群（czlq） 从文件《a.md》导入",
                                       owner="czzhy", llm_cfg=_REAL_CFG, chat_fn=_fake_chat(seen, {}))
    assert got.items and seen, "预检照样算了计划、问了 AI"
    assert (count(conn, "knowledge_pages"), count(conn, "change_log")) == before, "预检前后库里一行不变"


def _add(conn, slug, title, body, *, status="pending", source_ref="") -> int:
    page = Page(slug=slug, title=title, body=body, feature="format", layout="forms", kind="rule",
                status="pending", owner="", source="db", source_ref=source_ref)
    ok, said = store.add_page(conn, page, updated_by="张浩雨（czzhy）")
    assert ok, said
    if status != "pending":
        conn.execute("UPDATE knowledge_pages SET status = ? WHERE id = ?", (status, page.db_id))
        conn.commit()
    return page.db_id


def _fake_chat(seen: list, pairs: dict):
    """假模型：`pairs` 是 {新规则标题: (对方标题, 类型, 为什么)}，按提示词里的编号回。"""
    def fn(messages, **_kw):
        prompt = messages[0]["content"]
        seen.append(prompt)
        found = []
        for new_title, (old_title, kind, why) in pairs.items():
            new = re.search(r"\[(N\d+)\]【" + re.escape(new_title) + "】", prompt)
            old = re.search(r"\[([EN]\d+)\]【" + re.escape(old_title) + "】", prompt)
            if new and old:
                found.append({"new": new.group(1), "old": old.group(1), "kind": kind, "why": why})
        return SimpleNamespace(content=json.dumps({"conflicts": found}, ensure_ascii=False),
                               stopped=False, truncated=False)
    return fn


def test_the_preview_shows_counts_versions_and_the_ai_conflicts(conn, as_user, monkeypatch, tmp_path) -> None:
    """另一台电脑那份交上来之前就看得见：#8 还待确认，这份里的 common 三会存成 S-2、程序认出是两个版本；
    自己写的那一条，假 AI 说它和随包的「加工要求怎么排」矛盾。"""
    from bll.knowledge import snapshot

    monkeypatch.setattr(snapshot, "path", lambda: tmp_path / "pages.json")
    as_user(_who())
    eight = _add(conn, S, T, "补 mm、钢写成钢化，另外产品名称写全称。",
                 source_ref="从张浩雨（czzhy） 这台电脑上的转换规则迁来（旧 common 节第三条）")
    pairs = {"加工要求规则按此顺序": ("加工要求怎么排", "矛盾", "一条要切割写进合同，一条说切割不往合同上印")}
    got = migrate_rules.preview_legacy(conn, exported(A_TEXT), origin="由 李群（czlq） 从文件《张浩雨.md》导入",
                                       owner="czzhy", llm_cfg=_REAL_CFG, chat_fn=_fake_chat([], pairs))
    assert (len(got.items), got.unchanged, got.duplicate, got.rejected) == (2, 1, 0, 0)
    assert got.meta.get("from") == "czzhy" and "来自 czzhy" in got.meta_said()
    san, nine = got.items
    assert san.slug == f"{S}-2" and san.replaces == T, "撞名补 -2，确认后（二选一之后）接替随包那一条"
    assert [o.db_id for o in san.versions] == [eight] and got.version_count() == 1
    assert san.conflict_cell().startswith(f"两个版本（程序查出）：「{T}」#{eight}（待确认）")
    assert any(f"都是随程序发的「{T}」的改法" in line for line in san.detail_lines(got.shipped_titles))
    assert nine.slug == "加工要求规则按此顺序" and not nine.versions and not nine.replaces
    assert got.ai_ok and nine.ai == [("矛盾", "「加工要求怎么排」（随程序发）",
                                      "一条要切割写进合同，一条说切割不往合同上印")]
    assert nine.conflict_cell() == "矛盾：「加工要求怎么排」（随程序发）"
    assert "AI 按意思查了这 2 条要交的规则：1 处和别的规则冲突" in got.ai_note
    assert got.summary() == ("会交 2 条待确认的提议，1 条是出厂原样（新版随包的已经替它了），0 条库里已经有了。")


def test_without_a_model_the_preview_says_so(conn, as_user) -> None:
    as_user(_who())
    got = migrate_rules.preview_legacy(conn, A_TEXT, origin="由 李群 从文件《a.md》导入", owner="czzhy")
    assert got.items and not got.ai_ok and "mock" in got.ai_note, "测试里模型钉成 mock：如实说没查成"


def test_importing_proposes_exactly_what_the_migration_would(tmp_path, as_user, monkeypatch) -> None:
    from bll.store import db

    as_user(_who())
    text = exported(doc(SAN_EDITED, LIU, NINE, contract="五、加工要求照 common 第三条那样写全称。\n\n",
                        order="- 最右栏的备注照抄，一个字不改。\n- 业务经理原件上有就抄。\n"))
    a = db.connect(tmp_path / "a.db")
    b = db.connect(tmp_path / "b.db")
    try:
        origin = migrate_rules.import_origin("李群（czlq）", "张浩雨.erpfrules.md", "张浩雨")
        got = migrate_rules.import_legacy(a, text, origin=origin, updated_by="李群（czlq）")
        assert got.done and got.proposed == 4, got.said
        machine(monkeypatch, tmp_path, "zhy", text)
        ran = migrate_rules.run(b, "czzhy")
        assert ran.done and ran.proposed == 4, ran.said

        def shape(c):
            return [(p.slug, p.title, p.body, p.feature, p.layout, p.kind, p.priority, p.status, p.owner)
                    for p in rows(c)]
        assert shape(a) == shape(b), "交上去的和启动迁移逐条相同"
        imported, migrated = rows(a), rows(b)
        assert all(p.source_ref.startswith("由 李群（czlq） 从文件《张浩雨.erpfrules.md》导入（原是 张浩雨 的）")
                   for p in imported)
        assert all(p.source_ref.startswith("从张浩雨（czzhy） 这台电脑（PC-ZHY-2）上的转换规则迁来")
                   for p in migrated), "来历带电脑名"
        assert all(versions.is_moved(p.source_ref) for p in imported + migrated), "两种来历程序都认得是迁来 / 导入的"
        assert all(p.updated_by == "李群（czlq）" for p in imported), "导入的人记在提议人那一格"
    finally:
        a.close()
        b.close()


# ---------------------------------------------------------------- 驳回过的不再交（修补第 6 条）

def test_a_rejected_proposal_is_not_proposed_again_by_another_machine(conn, as_user, monkeypatch, tmp_path) -> None:
    as_user(_who())
    machine(monkeypatch, tmp_path, "A", A_TEXT)
    assert migrate_rules.run(conn, "czzhy").proposed == 2
    eight = next(p for p in rows(conn) if p.slug == S)
    as_user(_who("kb.review"))
    ok, said = store.resolve_conflict(conn, shipped(S), eight, updated_by="李群（czlq）")    # 二选一留随包的 = 驳回
    assert ok and "驳回" in said, said
    assert conn.execute("SELECT COUNT(*) FROM change_log WHERE action = ?",
                        (store.REJECT_ACTION,)).fetchone()[0] == 1
    as_user(_who())
    machine(monkeypatch, tmp_path, "B", A_TEXT)
    got = migrate_rules.run(conn, "czzhy")
    assert got.done and got.proposed == 0, got.said
    assert "1 条库里已经有了，1 条之前被驳回过" in got.said, got.said
    assert not any(p.slug == S for p in rows(conn)), "驳回过的那一条没再交上来"


def test_an_edited_proposal_comes_back_as_a_second_version(conn, as_user, monkeypatch, tmp_path) -> None:
    """#8 被审核的人改过正文（哪怕一个字）：第二台原样那条指纹对不上，交成 -2——程序认出是同一条的两个版本。"""
    as_user(_who())
    machine(monkeypatch, tmp_path, "A", A_TEXT)
    migrate_rules.run(conn, "czzhy")
    eight = next(p for p in rows(conn) if p.slug == S)
    as_user(_who("rules.edit", "kb.review"))
    eight.body = eight.body.replace("6mm白玻钢化", "6mm白玻钢化（审核时改过）")
    assert store.update_page(conn, eight.db_id, eight)[0]
    as_user(_who())
    machine(monkeypatch, tmp_path, "B", A_TEXT)
    got = migrate_rules.run(conn, "czzhy")
    assert got.proposed == 1, got.said
    second = next(p for p in rows(conn) if p.slug == f"{S}-2")
    pending, existing, _why = conflicts.gather(conn, "czzhy")
    pairs = [{c.new_id, c.old_id} for c in conflicts.version_conflicts(pending, existing)]
    assert {f"db:{eight.db_id}", f"db:{second.db_id}"} in pairs


# ---------------------------------------------------------------- 单机时迁过、后来连公司库（修补第 5 条③）

def test_a_standalone_migration_is_handed_to_the_company_once(tmp_path, as_user, monkeypatch) -> None:
    from bll.store import db

    as_user(_who())
    cfg = machine(monkeypatch, tmp_path, "B", A_TEXT)
    local = db.connect(tmp_path / "local.db")
    company = db.connect(tmp_path / "company.db")
    try:
        got = migrate_rules.run(local, "")                         # 没登录、单机 SQLite
        assert got.done and got.proposed == 2 and count(local, "knowledge_pages") == 2
        assert not (cfg / migrate_rules.LEGACY_NAME).exists() and list(cfg.glob("*.migrated-*.bak"))
        marker = json.loads((cfg / migrate_rules.MARKER_NAME).read_text(encoding="utf-8"))
        assert migrate_rules.LOCAL_KEY in marker["owners"] and marker["targets"] == []

        # 公司库里已经有自写的那一条（别的电脑先交过）：从留底再走一遍时跳过它
        machine(monkeypatch, tmp_path, "other", doc(NINE))
        assert migrate_rules.run(company, "czlq").proposed == 1
        monkeypatch.setattr(migrate_rules, "_config_dir", lambda: cfg)
        monkeypatch.setattr(migrate_rules, "_company_of", lambda _conn: "jxqc")
        got = migrate_rules.run(company, "czzhy")
        assert got.done and got.proposed == 1, got.said
        assert "1 条库里已经有了" in got.said
        assert [p.slug for p in rows(company)] == ["加工要求规则按此顺序", S]
        assert rows(company)[1].source_ref.startswith("从张浩雨（czzhy） 这台电脑（PC-ZHY-2）上的转换规则迁来")
        marker = json.loads((cfg / migrate_rules.MARKER_NAME).read_text(encoding="utf-8"))
        assert marker["targets"] == ["jxqc"] and "czzhy" in marker["owners"]

        monkeypatch.setattr(migrate_rules, "_RAN", set())          # 下一次启动
        again = migrate_rules.run(company, "czzhy")
        assert again.done and again.proposed == 0 and count(company, "knowledge_pages") == 2, "只走一次"
    finally:
        local.close()
        company.close()


@pytest.mark.parametrize(("owners", "rereads"), [
    ({"czzhy": "2026-10-01 10:00:00"}, False),                                 # 第一台 10-01 那种
    ({migrate_rules.LOCAL_KEY: "2026-09-30 09:00:00", "czzhy": "2026-10-01 10:00:00"}, False),
    ({migrate_rules.LOCAL_KEY: "2026-09-30 09:00:00"}, True),                  # 单机迁过、还没交过公司库
    ({migrate_rules.LOCAL_KEY: "2026-09-30 09:00:00", "czzhy": migrate_rules.NOTHING}, True),
])
def test_old_markers_count_a_person_who_really_migrated_as_done(conn, as_user, monkeypatch, tmp_path,
                                                                owners, rereads) -> None:
    """老标记（0.11～0.12 写的，没有 targets）：按人记过、真迁过的，一律当已迁过公司库，不重读留底；
    只记了「没有可迁的」不算迁过。"""
    as_user(_who())
    cfg = machine(monkeypatch, tmp_path, "old")
    (cfg / f"{migrate_rules.LEGACY_NAME}.migrated-20261001.bak").write_text(A_TEXT, encoding="utf-8")
    (cfg / migrate_rules.MARKER_NAME).write_text(json.dumps({"owners": owners}, ensure_ascii=False),
                                                 encoding="utf-8")
    monkeypatch.setattr(migrate_rules, "_company_of", lambda _conn: "jxqc")
    got = migrate_rules.run(conn, "czzhy")
    assert got.done and (got.proposed == 2) is rereads, got.said


# ---------------------------------------------------------------- 进程内一把锁（评审「启动与登录后可能同时跑」）

@pytest.mark.parametrize("second_owner", ["czzhy", "czlq"])
def test_two_threads_migrating_at_once_propose_only_once(tmp_path, as_user, monkeypatch, second_owner) -> None:
    """启动那一条与登录后那一条同时跑：没有锁时两边都在对方插入之前算好了已有指纹——公司库（MySQL）上
    同一份文件交两遍、第二份 slug 补成 -2；本机 SQLite 上后写的那一条撞「库被锁住」、没迁成（探针实测）。
    有锁就两条都迁成、只交一遍：同一个人第二条直接不跑；换了人也在锁里重读、文件已经改名，什么都不交。"""
    from bll.store import db

    as_user(_who())
    machine(monkeypatch, tmp_path, "A", A_TEXT)
    path = tmp_path / "race.db"
    db.connect(path).close()
    real = migrate_rules._existing_fingerprints
    gate = threading.Barrier(2)

    def slow(conn):
        got = real(conn)
        time.sleep(0.3)               # 没有锁的话，另一条线程正好在这时候也算完了已有指纹
        return got

    monkeypatch.setattr(migrate_rules, "_existing_fingerprints", slow)
    results: list = []

    def go(owner):
        c = db.connect(path)
        try:
            gate.wait(5)
            results.append(migrate_rules.run(c, owner))
        finally:
            c.close()

    threads = [threading.Thread(target=go, args=(o,)) for o in ("czzhy", second_owner)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    assert len(results) == 2 and all(r.done for r in results)
    c = db.connect(path)
    try:
        assert sorted(p.slug for p in rows(c)) == sorted([S, "加工要求规则按此顺序"]), "只交了一遍、没有 -2"
    finally:
        c.close()


# ---------------------------------------------------------------- 设置页登录成功就迁（修补第 5 条②）

def test_logging_in_runs_the_warm_up_once_in_the_background(monkeypatch) -> None:
    from PySide6.QtWidgets import QApplication

    QApplication.instance() or QApplication([])
    from activity.settings_activity import SettingsActivity
    from bll.auth import provision
    from bll.knowledge import startup

    calls: list = []
    monkeypatch.setattr(startup, "warm", lambda: calls.append(threading.current_thread().name))
    monkeypatch.setattr(provision, "login_and_provision", lambda u, p: (True, ["已登录"], "jxqc"))
    page = SettingsActivity()
    try:
        page._login_user.setText("czzhy")                    # noqa: SLF001
        page._login_pass.setText("pw")                       # noqa: SLF001
        page._do_login()                                     # noqa: SLF001
        page._warm_thread.join(10)                           # noqa: SLF001
        assert calls == ["knowledge-warm-after-login"], "登录成了：后台跑一次，不在界面线程上"
        monkeypatch.setattr(provision, "login_and_provision", lambda u, p: (False, ["账号或密码不对。"], ""))
        page._warm_thread = None                             # noqa: SLF001
        page._login_pass.setText("bad")                      # noqa: SLF001
        page._do_login()                                     # noqa: SLF001
        assert page._warm_thread is None and calls == ["knowledge-warm-after-login"], "没登录成不跑"   # noqa: SLF001
    finally:
        page.deleteLater()


# ---------------------------------------------------------------- 知识库页签（离屏）

@pytest.fixture
def page(monkeypatch, tmp_path):
    from PySide6.QtWidgets import QApplication

    QApplication.instance() or QApplication([])
    from activity import knowledge_pages_panel as panel_mod
    from activity.dict_activity import DictActivity
    from bll.store import db

    monkeypatch.setattr(db, "default_db_path", lambda: tmp_path / "erpf.db")
    monkeypatch.setattr(panel_mod.PagesPanel, "_conflict_threads", False)
    p = DictActivity()
    p._exec_dialogs = False            # noqa: SLF001
    p._confirm_dialogs = False         # noqa: SLF001
    yield p
    p.deleteLater()


def _db_rows():
    from bll.store import db

    c = db.connect()
    try:
        return rows(c)
    finally:
        c.close()


def test_importing_an_old_file_in_the_rules_tab_previews_first(page, tmp_path) -> None:
    path = tmp_path / "张浩雨.erpfrules.md"
    path.write_text(exported(A_TEXT), encoding="utf-8")
    panel = page._rules                                                          # noqa: SLF001
    assert panel.import_from(str(path)) == "" and _db_rows() == [], "窗没点「交上去」：一个字都不写"
    dlg = panel.last_legacy_dialog
    assert dlg is not None and type(dlg).__name__ == "LegacyRulesDialog"
    assert "会交 2 条待确认的提议，1 条是出厂原样" in dlg.head_text() and "来自 czzhy" in dlg.head_text()
    assert dlg.cell_text(0, "接替随程序发的") == T and dlg.cell_text(1, "标题") == "加工要求规则按此顺序"
    assert "mock" in dlg.ai_text(), "AI 那一步没查成要说出来"

    panel.legacy_hook = lambda d: (d.set_owner("张浩雨"), True)[1]
    said = panel.import_from(str(path))
    assert said.startswith("来历：文件《张浩雨.erpfrules.md》。交了 2 条待确认的提议"), said
    got = _db_rows()
    assert [p.status for p in got] == ["pending", "pending"]
    assert all("从文件《张浩雨.erpfrules.md》导入（原是 张浩雨 的）" in p.source_ref for p in got)
    assert panel.hint.text() == said
    again = panel.import_from(str(path))
    assert again == ("《张浩雨.erpfrules.md》里没有要交的：1 条是出厂原样（新版随包的已经替它了），"
                     "2 条库里已经有了。"), again


def test_the_preview_window_shows_what_the_ai_found(page, tmp_path, monkeypatch) -> None:
    def fake_check(pending, existing, **_kw):
        new = next(p for p in pending if p.title == "加工要求规则按此顺序")
        old = next(p for p in existing if p.slug == "fmt-requirements-order")
        return conflicts.Report(ok=True, checked=[p.id for p in pending], conflicts=[
            conflicts.Conflict(new.id, old.id, "矛盾", "一条要切割写进合同，一条说切割不往合同上印")])

    monkeypatch.setattr(conflicts, "check", fake_check)
    path = tmp_path / "old.md"
    path.write_text(A_TEXT, encoding="utf-8")
    panel = page._rules                                                          # noqa: SLF001
    panel.import_from(str(path))
    dlg = panel.last_legacy_dialog
    assert dlg.cell_text(1, "冲突").startswith("矛盾：「加工要求怎么排」（随程序发）")
    assert "1 处和别的规则冲突（AI 看出来的，需人工核实）" in dlg.ai_text()


def test_the_ai_step_runs_in_the_background_and_fills_only_the_open_window(page, tmp_path, monkeypatch) -> None:
    """AI 那一步在后台线程里跑（强模型几秒到几十秒，不能卡住界面）：跑着的时候那一行写在查，回来填进开着的那一扇；
    窗已经关了，晚到的结果不往里填。"""
    from PySide6.QtWidgets import QApplication

    from activity import knowledge_pages_panel as panel_mod

    monkeypatch.setattr(panel_mod.PagesPanel, "_conflict_threads", True)

    def slow_check(pending, existing, **_kw):
        time.sleep(0.2)
        return conflicts.Report(ok=True, checked=[p.id for p in pending], conflicts=[])

    monkeypatch.setattr(conflicts, "check", slow_check)
    path = tmp_path / "old.md"
    path.write_text(A_TEXT, encoding="utf-8")
    panel = page._rules                                                          # noqa: SLF001

    def settle() -> None:
        deadline = time.time() + 10
        while panel.workers_running() and time.time() < deadline:
            QApplication.processEvents()
            time.sleep(0.02)
        QApplication.processEvents()

    seen: list = []

    def hook(dlg):
        seen.append(dlg.ai_text())
        settle()
        seen.append(dlg.ai_text())
        return False

    panel.legacy_hook = hook
    panel.import_from(str(path))
    assert seen[0] == "正在让 AI 按意思查这 2 条和已有规则有没有冲突…"
    assert seen[1] == "AI 按意思查了这 2 条要交的规则：没有发现冲突。"

    closed: list = []
    panel.legacy_hook = lambda dlg: (closed.append(dlg), False)[1]
    panel.import_from(str(path))
    settle()
    assert closed[0].ai_text().startswith("正在让 AI"), "窗已经关了：晚到的结果不往里填"


def test_the_knowledge_tab_refuses_an_old_rule_file(page, tmp_path) -> None:
    path = tmp_path / "old.erpfrules.md"
    path.write_text(exported(A_TEXT), encoding="utf-8")
    said = page._pages.import_from(str(path))                                   # noqa: SLF001
    assert said == migrate_rules.NOT_KNOWLEDGE_SAID == "这份是旧的转换规则文件，公司知识这里不收。"
    assert _db_rows() == [] and page._pages.last_legacy_dialog is None           # noqa: SLF001


def test_the_rules_tab_says_an_old_file_is_still_waiting_here(page) -> None:
    from bll.config import user_config_dir

    page.refresh_skills()
    assert migrate_rules.LEFTOVER_SAID not in page._rules.hint.text()           # noqa: SLF001
    (user_config_dir() / migrate_rules.LEGACY_NAME).write_text(A_TEXT, encoding="utf-8")
    page.refresh_skills()
    assert migrate_rules.LEFTOVER_SAID in page._rules.hint.text()               # noqa: SLF001
    page.refresh_pages()
    assert migrate_rules.LEFTOVER_SAID not in page._pages.hint.text(), "公司知识页签不说这件事"   # noqa: SLF001


def test_the_preview_window_carries_only_names_and_data(monkeypatch) -> None:
    """窗上的字只有名字与数据（铁律 12）、纯文字（铁律 5）。三枚数据标签的对象名要登进
    `tests/hint_allowlist.DATA_LABELS`（那份登记表归别的会话，这里先临时放进去照样扫一遍）。"""
    from PySide6.QtWidgets import QApplication

    QApplication.instance() or QApplication([])
    from tests import hint_allowlist as allow
    from tests.test_no_hints_ui import runtime_offenders
    from tests.test_plain_text_ui import _offenders, _visible_texts
    from ui.widgets.legacy_rules_dialog import LegacyRulesDialog, demo_preview

    for name in ("legacyRulesHead", "legacyRulesDetail", "legacyRulesAiNote"):
        monkeypatch.setitem(allow.DATA_LABELS, name, "导入旧转换规则的预检窗：计划与冲突（数据）")
    dlg = LegacyRulesDialog(None, demo_preview(), file_name="示例.erpfrules.md")
    try:
        found = _visible_texts(dlg) + [("窗口标题", dlg.windowTitle())]
        assert not _offenders(found)
        assert not runtime_offenders(dlg, "LegacyRulesDialog")
        assert "两个版本（程序查出）" in dlg.cell_text(0, "冲突") and dlg.cell_text(1, "冲突").startswith("矛盾")
    finally:
        dlg.deleteLater()
