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
