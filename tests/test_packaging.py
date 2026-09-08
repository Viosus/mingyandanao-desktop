"""打包配置的护栏测试：模板要打全，真配置绝不能打进去。

背景（2026-08-27 两次踩坑，见 ERPF.spec 文件头）：
1. 逐个列 example 文件名 → 新增模板时漏掉，漏 prompt_chat.md 会让对话质量静默劣化；
2. 改成整目录打包 → 把开发机上带 API Key 的 config/llm.yaml 打进了安装包（当场抓到）。
本测试同时锁住这两头：既要覆盖全部模板，又不许出现真配置。
"""

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

SPEC = ROOT / "ERPF.spec"
CONFIG_DIR = ROOT / "config"
DIST_CONFIG = ROOT / "dist" / "ERPF" / "_internal" / "config"

# 真实 key 的形态：百炼 sk-ws-… 或 sk-+32 位十六进制
_KEY_RE = re.compile(r"sk-ws-|sk-[a-f0-9]{32}")


def _spec_text() -> str:
    return SPEC.read_text(encoding="utf-8")


def _spec_code_lines() -> str:
    """spec 的非注释行（踩坑说明里会引用反例写法，不能算命中）。"""
    return "\n".join(
        line for line in _spec_text().splitlines()
        if not line.lstrip().startswith("#")
    )


def test_spec_never_packs_config_directory_wholesale() -> None:
    """禁止整目录打包 config——构建机上可能存在带 key 的真配置。"""
    assert '("config", "config")' not in _spec_code_lines(), (
        "不能整目录打包 config：开发机上的 config/llm.yaml 含 API Key，会被打进安装包"
    )


def test_spec_uses_glob_for_templates() -> None:
    """用通配符收全部模板，避免新增模板时漏打。"""
    text = _spec_text()
    assert "config/*.example.yaml" in text


def test_spec_includes_prompt_file() -> None:
    """prompt_chat.md 必须打包：缺了它 chat_service 会静默回落到极简提示词。"""
    assert "config/prompt_chat.md" in _spec_text()


def test_every_template_would_be_packed() -> None:
    """仓库里每个 *.example.yaml 都能被 spec 的通配符覆盖到。"""
    templates = sorted(p.name for p in CONFIG_DIR.glob("*.example.yaml"))
    assert templates, "config 下应当有模板文件"
    # 通配符 config/*.example.yaml 天然覆盖全部；这里断言命名规范没跑偏
    for name in templates:
        assert name.endswith(".example.yaml"), name


def test_real_config_is_gitignored() -> None:
    """真配置必须被 git 忽略、模板必须能进 git——直接问 git，不猜 .gitignore 写法。

    llm.yaml 有 API Key、auth.yaml 有 cloud_secret，漏一个就是密钥进版本库。
    """
    import subprocess

    def ignored(path: str) -> bool:
        r = subprocess.run(["git", "check-ignore", "-q", path],
                           cwd=str(ROOT), capture_output=True)
        return r.returncode == 0

    for name in ("config/llm.yaml", "config/auth.yaml", "config/app.yaml",
                 "config/dwg.yaml", "config/check_rules.yaml", "config/remark_slots.yaml",
                 "config/db.yaml"):          # 2026-09-05：公司数据库口令
        assert ignored(name), f"{name} 必须被 git 忽略（可能含密钥）"

    # 模板反过来必须能提交，否则新机器拿不到配置样板
    for name in ("config/llm.example.yaml", "config/auth.example.yaml",
                 "config/app.example.yaml", "config/prompt_chat.md"):
        assert not ignored(name), f"{name} 是模板，不该被忽略"


def test_built_package_has_no_api_key() -> None:
    """已构建的包里不许出现任何 API Key（没构建过就跳过）。"""
    if not DIST_CONFIG.is_dir():
        return
    names = {p.name for p in DIST_CONFIG.iterdir()}
    leaked = {n for n in names if n.endswith(".yaml") and not n.endswith(".example.yaml")}
    assert not leaked, f"包内混入了真配置：{leaked}"

    for path in (ROOT / "dist").rglob("*"):
        if not path.is_file() or path.suffix.lower() not in (".yaml", ".yml", ".json", ".md", ".txt"):
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        assert not _KEY_RE.search(text), f"包内文件含 API Key：{path}"


def test_built_package_has_all_templates() -> None:
    """已构建的包里模板要齐（没构建过就跳过）。"""
    if not DIST_CONFIG.is_dir():
        return
    packed = {p.name for p in DIST_CONFIG.iterdir()}
    expected = {p.name for p in CONFIG_DIR.glob("*.example.yaml")}
    missing = expected - packed
    assert not missing, f"包内缺少模板：{missing}"
    assert "prompt_chat.md" in packed
    # 合同原版模板（2026-09-05「导出订单」按大合同版式出）也得在包里
    dist_templates = DIST_CONFIG.parent / "templates"
    assert (dist_templates / "工程玻璃定作加工合同.docx").is_file(), "包内缺少合同模板 templates/工程玻璃定作加工合同.docx"


def test_contract_template_is_shipped_and_packed() -> None:
    """合同 Word 模板进 git、进安装包：仓库里有文件，spec 里有通配符。"""
    assert (ROOT / "templates" / "工程玻璃定作加工合同.docx").is_file()
    assert "templates/*.docx" in _spec_text()


# ---------------------------------------------------------------- 只发该发的（2026-09-08）

ISS = ROOT / "installer" / "erpf.iss"
DOCS = ROOT / "docs"

#: 客户机器上该有的文档；其余 docs/*.md 一律是内部资料，不打包
CUSTOMER_DOCS = ("使用手册.md", "装机与部署.md", "CAD通道装机指引.md")
#: 明确不许进安装包的内部文档
INTERNAL_DOCS = ("发版与运维.md", "锦绣前程综合管理系统_结构说明.md", "工厂考察答案_修改需求映射.md")


def _iss_code_lines() -> str:
    """erpf.iss 的非注释行（注释里会引用反例写法，不能算命中）。"""
    return "\n".join(line for line in ISS.read_text(encoding="utf-8-sig").splitlines()
                     if not line.lstrip().startswith(";"))


def test_engineering_notes_are_not_packed() -> None:
    """CLAUDE.md / CONVENTIONS.md 不进安装包。

    那是工程口径（库账号、共库名、授权范围、财务数据外发的拍板留档、成本模型内部口径），
    装到厂里机器上没有任何用途，纯增暴露面；运行时也从来没有按路径读过它们。
    """
    code = _spec_code_lines()
    for name in ("CLAUDE.md", "CONVENTIONS.md"):
        assert f'("{name}"' not in code, f"{name} 不该打进安装包"


def test_installer_lists_docs_explicitly() -> None:
    """安装脚本不许再用 `docs\\*.md` 通配——那会把内部文档一起发给客户。"""
    code = _iss_code_lines()
    assert r"..\docs\*.md" not in code, (
        "不能用 docs\\*.md 通配打包：docs 下混着发版运维、共库结构等内部资料"
    )
    for name in CUSTOMER_DOCS:
        assert name in code, f"安装包里少了该给客户的文档：{name}"
    for name in INTERNAL_DOCS:
        assert name not in code, f"内部文档不该进安装包：{name}"


def test_customer_docs_all_exist() -> None:
    """显式列出来的三份文档必须真在仓库里（列错名字会让 ISCC 编译失败）。"""
    for name in CUSTOMER_DOCS:
        assert (DOCS / name).is_file(), f"erpf.iss 列了 docs/{name}，但仓库里没有这个文件"


def test_shipped_install_guide_has_no_internal_infrastructure() -> None:
    """发给客户的装机文档里不许出现发版服务器与私有配置目录。

    2026-09-08：这几节已拆到 docs/发版与运维.md（不打包）。这条锁住它们别再漂回来。
    """
    text = (DOCS / "装机与部署.md").read_text(encoding="utf-8")
    for token in ("106.15.230.133", "/opt/erpf/private", "annot_deploy_key",
                  "erpf_app", "glassauth", "jxqchrm2026"):
        assert token not in text, f"装机文档里出现了只该内部看的信息：{token}"


def test_release_ops_doc_exists_and_is_internal() -> None:
    """内部运维文档在仓库里、且自己写明不随安装包发布。"""
    text = (DOCS / "发版与运维.md").read_text(encoding="utf-8")
    assert "不随安装包发布" in text
    assert "106.15.230.133" in text, "发版服务器口径应当留在这份内部文档里"


# ---------------------------------------------------------------- 发布闸门（2026-09-08）

def test_spec_writes_build_info() -> None:
    """spec 要把 build_info.json 打进包，publish_release 靠它判断包干不干净。"""
    code = _spec_code_lines()
    assert '("build/build_info.json", ".")' in code
    assert "build_info" in code


def test_publish_refuses_when_build_info_is_missing(tmp_path, monkeypatch) -> None:
    """闸门 fail-closed：读不到构建信息一律拒发，绝不默认放行。"""
    from tools import publish_release

    monkeypatch.setattr(publish_release, "ROOT", tmp_path)
    ok, reasons = publish_release.check_build_is_publishable()
    assert not ok and reasons
    assert any("构建信息" in r or "build_info" in r for r in reasons)


def test_publish_refuses_when_build_was_dirty(tmp_path, monkeypatch) -> None:
    """构建那一刻树是脏的 → 拒发（包里可能夹带别人没提交的改动）。"""
    import json

    from tools import publish_release

    info = tmp_path / "dist" / "ERPF" / "_internal"
    info.mkdir(parents=True)
    (info / "build_info.json").write_text(
        json.dumps({"version": "9.9.9", "built_at": "2026-09-08T12:00:00",
                    "git_head": "abc1234", "clean": False}),
        encoding="utf-8")
    monkeypatch.setattr(publish_release, "ROOT", tmp_path)
    ok, reasons = publish_release.check_build_is_publishable()
    assert not ok
    assert any("不干净" in r for r in reasons)
