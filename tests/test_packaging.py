"""打包配置的护栏测试：模板要打全，真配置绝不能打进去。

背景（2026-08-27 两次踩坑，见 ERPF.spec 文件头）：
1. 逐个列 example 文件名 → 新增模板时漏掉，漏 prompt_chat.md 会让对话质量静默劣化；
2. 改成整目录打包 → 把开发机上带 API Key 的 config/llm.yaml 打进了安装包（当场抓到）。
本测试同时锁住这两头：既要覆盖全部模板，又不许出现真配置。
"""

import re
import sys
from pathlib import Path

import pytest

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


#: 打包清单要列文件的四处：两份 spec 的 datas、两份安装脚本的 [Files]
_PACK_LISTS = (ROOT / "ERPF.spec", ROOT / "ERPF_win7.spec",
               ROOT / "installer" / "erpf.iss", ROOT / "installer" / "erpf_win7.iss")


def test_spec_includes_prompt_files_by_glob() -> None:
    """提示词按 `config/prompt_*.md` 通配打包，四处清单都是。

    2026-09-16 发 0.6.11 前审出：`prompt_chat.md` 按名单列着，新加的 `prompt_check_ai.md`
    四处都漏了，包里没有它，装出来的 AI 核对只剩内置的一句话兜底——全套测试与离屏自检全绿。
    与 08-27「逐个列 example 文件名会漏」是同一个教训，yaml 当时改了通配、md 没改。
    """
    for path in _PACK_LISTS:
        text = path.read_text(encoding="utf-8-sig")
        assert "prompt_*.md" in text, f"{path.name} 里提示词没有按 prompt_*.md 通配打包"
        assert "prompt_chat.md" not in "\n".join(
            line for line in text.splitlines()
            if not line.lstrip().startswith(("#", ";"))), \
            f"{path.name} 还在按文件名单列 prompt_chat.md（该走通配）"


def test_every_prompt_file_would_be_packed() -> None:
    """仓库 config 下的每一份提示词都要能被 `prompt_*.md` 通配覆盖到——起名跑偏就漏打。"""
    prompts = sorted(p.name for p in CONFIG_DIR.glob("*.md"))
    assert "prompt_chat.md" in prompts and "prompt_check_ai.md" in prompts
    for name in prompts:
        assert name.startswith("prompt_") and name.endswith(".md"), \
            f"config/{name} 不匹配 prompt_*.md，不会进安装包"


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
    prompts = {p.name for p in CONFIG_DIR.glob("prompt_*.md")}
    assert prompts <= packed, f"包内缺少提示词：{prompts - packed}"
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


#: 只该内部看的东西。凑齐这几样 + 一个口令，就能替换下载页上的安装包、或者对库账号爆破。
_INTERNAL_TOKENS = ("/opt/erpf", "annot_deploy_key", "erpf_app", "glassauth", "jxqchrm2026",
                    "root@")

#: 唯一的例外：账号服务地址。客户机器**必须**够得着它才登得上（登录之前什么配置都还没有），
#: 而它本来就挂着免登录下载页，不是秘密。只许出现在 auth.example.yaml 的 base_url。
#: 2026-09-25（改版 P8a）加第二处 brain.example.yaml：「客户」「会话记录」两页的数据在明言大脑手机版
#: 服务器上，那是**同一台主机**的 /sales 路径（手机端装机时人人都要填的地址），客户机器同样必须够得着；
#: 那份模板里没有任何账号、口令或目录，主机另有代码级白名单（auth_provision.base_url_allowed）把关。
_ADDRESS_OK_IN = {"auth.example.yaml", "brain.example.yaml"}


def _without_base_url_line(text: str) -> str:
    """摘掉顶格的 `base_url:` 那一行之后剩下的内容（2026-09-25 复核 R3#9）。

    例外只放行**那一行**：只按文件名放行等于整份文件里写多少遍地址都行——注释里再点一遍
    「服务器在某某地址」，就又成了一份随包发出去的内部说明。
    """
    return "\n".join(line for line in text.splitlines() if not line.startswith("base_url:"))


def _address_offense(name: str, text: str) -> str:
    """这份随包文件里服务器地址出现得对不对；对返回空串，不对返回原因。"""
    if "106.15.230.133" not in text:
        return ""
    if name not in _ADDRESS_OK_IN:
        return f"服务器地址（只允许出现在 {_ADDRESS_OK_IN} 的 base_url 那一行）"
    if "106.15.230.133" in _without_base_url_line(text):
        return "服务器地址出现在 base_url 那一行之外（注释里也不行）"
    return ""


def test_the_address_exception_covers_only_the_base_url_line() -> None:
    """放行的只是 base_url 那一行：同一份模板的注释里再写一遍地址照样拦（R3#9）。"""
    ok = 'base_url: "http://106.15.230.133/sales"\ntimeout:\n  read_s: 20\n'
    assert _address_offense("brain.example.yaml", ok) == ""
    in_comment = "# 服务器在 106.15.230.133，别外传\n" + ok
    assert _address_offense("brain.example.yaml", in_comment)
    indented = 'meetings:\n  base_url: "http://106.15.230.133/x"\n'      # 不是顶格那一行也不放行
    assert _address_offense("brain.example.yaml", indented)
    assert _address_offense("llm.example.yaml", ok)                          # 名单外的文件一行都不行


def _shipped_text_files() -> list:
    """**真正会装到客户机器上的**每一份文本文件。

    判据不是"我觉得哪些会发"，而是照着两个安装脚本的 [Files] 段与 spec 的 datas 列的：
    config/*.example.yaml + config/prompt_*.md + 显式列出的那三份 docs。
    """
    out = [p for p in sorted((ROOT / "config").glob("*.example.yaml"))]
    out += sorted((ROOT / "config").glob("prompt_*.md"))
    out += [DOCS / name for name in ("使用手册.md", "装机与部署.md", "CAD通道装机指引.md")]
    return [p for p in out if p.is_file()]


def test_shipped_files_have_no_internal_infrastructure() -> None:
    """**随包发出去的每一份文本**里都不许出现发版服务器、私有配置目录、共库名与库账号名。

    2026-09-08 第一版只扫 `docs/装机与部署.md` 一份——那几节当时刚从它里面拆去
    `docs/发版与运维.md`（不打包），护栏就照着那一份写了。
    2026-09-15 放行前审查出**同一批词从 config 模板那条路照样进了每一台工厂机器**：
    装好的机器上 `_internal/config/paths.example.yaml` 里逐字写着
    「例：root@<发版服务器IP>」「例：/opt/erpf/dist」，llm 模板里写着密钥存在
    `/opt/erpf/private/llm.yaml`，db 模板里写着共库叫什么、应用账号叫什么。
    任何能打开记事本的人一次就读全「往哪台机器、用哪个账号传安装包」和「爆破哪个库账号」。
    在产物里实见（dist/ERPF/_internal/config/ 与 Win7 那份都有），而全套测试与离屏自检全绿
    ——因为没有任何一条断言看过随包发出去的模板正文。
    **所以这条测试的射程必须是「会发出去的全部文件」，不是某一份**。
    新增随包文件时，把它加进 `_shipped_text_files()`。
    """
    offenders = []
    for path in _shipped_text_files():
        text = path.read_text(encoding="utf-8")
        for token in _INTERNAL_TOKENS:
            if token in text:
                offenders.append(f"{path.name}: {token}")
        why = _address_offense(path.name, text)
        if why:
            offenders.append(f"{path.name}: {why}")
    assert not offenders, (
        "这些会装到客户机器上的文件里有只该内部看的信息：" + chr(10) + "  "
        + (chr(10) + "  ").join(offenders))


def test_the_shipped_file_list_is_not_silently_short() -> None:
    """护栏自身别缩水：config 下每一份 *.example.yaml 都要在射程里。

    上一版的毛病不是判据错，是**射程只有一份文件**。这条盯着射程本身。
    """
    listed = {p.name for p in _shipped_text_files()}
    for tpl in (ROOT / "config").glob("*.example.yaml"):
        assert tpl.name in listed, f"{tpl.name} 会随包发出去，却不在护栏的射程里"


#: 见过的厂名 / 客户名 / 公司标识（2026-09-28 用户：「这个软件不只是给锦绣前程用的，注意写死的
#: 内容的边界，不能影响到别的公司使用」）。**这只是回归护栏**：名单只收查到过的名字，拦的是它们
#: 再被写回随包文件；名单外的新客户它拦不住，往随包文件里加字时仍要问一句「这是不是只对一家厂成立」。
_ONE_FACTORY_WORDS = ("锦绣", "jxqc", "冠鲁", "金昌达", "沐鑫", "格拉斯", "米兰之窗", "保建", "海兴",
                      "江河", "沧州", "青县")
#: 手机号，与「四位一组」写法的银行账号
_PRIVATE_NUMBER_RE = re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)|\d{4} \d{4} \d{4}")


def test_shipped_text_names_no_particular_factory_or_customer() -> None:
    """随包发出去的文本不写某一家厂、某一家客户的名字、电话、账号。

    这些文件装到**每一家**用这个软件的厂的机器上：提示词发给模型、模板注释有人读、手册有人照着做。
    写着一家厂的名字，别的厂出的单据、读到的说明就带着它（原先 `ai_form._DOC_ZH` 把订单叫
    「锦绣前程玻璃有限责任公司订单」，别的厂转订单模型看到的也是这句）。一家厂自己的东西放公司知识
    （公司库）或数据盘上的本机文件；印在单据上的厂名、户头、话术放本厂资料（`bll/company.py`，
    按公司下发）。`templates/` 那几份单据模板另有一条（下一条用例）。
    """
    offenders = []
    for path in _shipped_text_files():
        for i, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            hit = next((w for w in _ONE_FACTORY_WORDS if w in line), "")
            if not hit:
                m = _PRIVATE_NUMBER_RE.search(line)
                hit = m.group(0) if m else ""
            if hit:
                offenders.append(f"{path.name}:{i}: {hit}")
    assert not offenders, (
        "这些随包文件里写着某一家厂或客户的东西（别的公司装上也带着）：" + chr(10) + "  "
        + (chr(10) + "  ").join(offenders))


#: 单据模板上一串十位以上的数字，只可能是某一家的账号、行号、电话——模板里一个都不该有
_LONG_NUMBER_RE = re.compile(r"(?<!\d)\d{10,}(?!\d)|(?<!\d)0\d{2,3}-\d{7,8}(?!\d)")


def _template_texts(path: Path) -> list[str]:
    """一份单据模板上**印出来的字**（xlsx 逐格、docx 逐段 + 表格 + 页眉页脚）。"""
    if path.suffix.lower() == ".xlsx":
        from openpyxl import load_workbook

        wb = load_workbook(str(path))
        try:
            return [str(c.value) for ws in wb.worksheets for row in ws.iter_rows()
                    for c in row if isinstance(c.value, str)]
        finally:
            wb.close()
    import docx

    doc = docx.Document(str(path))
    out = [p.text for p in doc.paragraphs]
    out += [c.text for t in doc.tables for r in t.rows for c in r.cells]
    for section in doc.sections:
        for part in (section.header, section.footer):
            out += [p.text for p in part.paragraphs]
    return out


def test_shipped_templates_name_no_particular_factory() -> None:
    """随包发的单据模板（`templates/`）上不许印某一家厂的厂名、地址、电话、开户行、账号。

    2026-09-28 之前加工承揽合同、Word 大合同、订单、订货明细四份模板把原版那家厂的这些东西
    直接印在格子里——换一家厂装上，导出的合同落款与**收款账号**都是那家的。用户拍板
    「现在就做」之后改成 `{{company_*}}` 占位格，由本厂资料（`bll/company.py`，按公司下发）填。
    """
    pytest.importorskip("openpyxl")
    pytest.importorskip("docx")
    offenders = []
    for path in sorted((ROOT / "templates").iterdir()):
        if path.suffix.lower() not in (".xlsx", ".docx"):
            continue
        for text in _template_texts(path):
            hit = next((w for w in _ONE_FACTORY_WORDS if w in text), "")
            if not hit:
                m = _PRIVATE_NUMBER_RE.search(text) or _LONG_NUMBER_RE.search(text)
                hit = m.group(0) if m else ""
            if hit:
                offenders.append(f"{path.name}: {hit}")
    assert not offenders, (
        "这些随包发的单据模板上印着某一家厂的东西（别的公司导出的单据也带着）：" + chr(10) + "  "
        + (chr(10) + "  ").join(dict.fromkeys(offenders)))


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
